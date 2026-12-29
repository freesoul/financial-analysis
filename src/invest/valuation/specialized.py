"""Specialised valuation models: banks, REITs, commodity producers, growth/loss, insurers, utilities, projects, distress."""
# ruff: noqa: E501

# pylint: disable=line-too-long,duplicate-code

from __future__ import annotations

from ..coercion import strict_float
from ..errors import ModelValidationError
from .common import equity_bridge, expand_path
from .common import finite_float as _finite
from .dcf import validate_discount_rates
from .forecasting import build_fcff_forecast


def _path(values, horizon: int, name: str) -> list[float]:
    return expand_path(values, horizon, name, scalarize_non_sequences=True)


def bank_residual_income(
    *,
    book_value_common_equity: float,
    shares: float,
    cost_of_equity: float,
    roe_path: list[float],
    terminal_roe: float,
    terminal_growth: float,
    payout_ratio: float | None = None,
    capital_ratio: float | None = None,
    minimum_capital_ratio: float = 0.08,
    nonperforming_loan_ratio: float | None = None,
    coverage_ratio: float | None = None,
    currency: str = "USD",
) -> dict:
    """Residual income / justified P/B valuation for banks and lenders."""
    bv0 = _finite(book_value_common_equity, "book_value_common_equity")
    share_count = _finite(shares, "shares")
    coe = _finite(cost_of_equity, "cost_of_equity")
    g = _finite(terminal_growth, "terminal_growth")
    terminal = _finite(terminal_roe, "terminal_roe")
    if bv0 <= 0 or share_count <= 0:
        raise ModelValidationError("book value and shares must be positive")
    if coe <= g:
        raise ModelValidationError("cost_of_equity must exceed terminal growth")
    if terminal_growth < -0.05 or terminal_roe < 0:
        raise ModelValidationError("terminal ROE/growth out of feasible range")
    horizon = len(roe_path)
    if horizon < 1:
        raise ModelValidationError("roe_path cannot be empty")
    if payout_ratio is not None and not 0 <= _finite(payout_ratio, "payout_ratio") <= 1:
        raise ModelValidationError("payout_ratio must be between 0 and 1")
    checks = []
    if capital_ratio is not None:
        checks.append({"name": "minimum_capital_ratio", "passed": capital_ratio >= minimum_capital_ratio, "message": f"Capital ratio {capital_ratio:.2%} vs minimum {minimum_capital_ratio:.2%}"})
    if nonperforming_loan_ratio is not None and coverage_ratio is not None:
        checks.append(
            {
                "name": "asset_quality_coverage",
                "passed": nonperforming_loan_ratio <= 0.08 and coverage_ratio >= 0.6,
                "severity": "warning",
                "message": f"NPL ratio {nonperforming_loan_ratio:.2%}, coverage {coverage_ratio:.2%}",
            }
        )
    bv = bv0
    pv_ri = 0.0
    rows = []
    for year, roe in enumerate(roe_path, start=1):
        roe_value = _finite(roe, "roe")
        earnings = bv * roe_value
        dividends = earnings * (payout_ratio if payout_ratio is not None else max(0.0, 1.0 - terminal_growth / max(terminal, 1e-9)))
        residual_income = (roe_value - coe) * bv
        discount = 1.0 / ((1.0 + coe) ** year)
        pv_ri += residual_income * discount
        next_bv = bv + earnings - dividends
        rows.append(
            {
                "year": year,
                "opening_book": bv,
                "roe": roe_value,
                "earnings": earnings,
                "dividends": dividends,
                "residual_income": residual_income,
                "pv_residual_income": residual_income * discount,
                "closing_book": next_bv,
            }
        )
        bv = next_bv
    terminal_residual = (terminal - coe) * bv
    terminal_value_ri = terminal_residual / (coe - g) if coe > g else 0.0
    pv_terminal = terminal_value_ri / ((1.0 + coe) ** horizon)
    equity_value = bv0 + pv_ri + pv_terminal
    value_per_share = equity_value / share_count
    justified_pb = (terminal - g) / (coe - g)
    implied_pb = equity_value / bv0
    if terminal < coe:
        checks.append({"name": "terminal_roe_vs_coe", "passed": False, "severity": "warning", "message": "Terminal ROE below cost of equity destroys value on book; justified P/B below 1"})
    return {
        "model": "bank_residual_income",
        "currency": currency,
        "rows": rows,
        "pv_residual_income": pv_ri,
        "terminal_residual_income": terminal_residual,
        "pv_terminal_residual_income": pv_terminal,
        "book_value_common_equity": bv0,
        "equity_value": equity_value,
        "value_per_share": value_per_share,
        "justified_pb_multiple": justified_pb,
        "implied_pb_multiple": implied_pb,
        "checks": checks,
        "limitations": [
            "Bank accounting: book value, provisioning and capital metrics must be reconciled; residual income assumes clean surplus accounting; loan losses and risk-weighted asset growth are not separately stochastic."
        ],
    }


# ---------------------------------------------------------------------------
# Actual-vs-guidance observation contract (WP3)
#
# Issuer-reported REIT metrics are usable as valuation inputs only when they are
# actuals. Guidance/forward values are never silently substituted for trailing
# actuals: an observation supplied as guidance is reported as missing actual
# evidence. Plain legacy numbers carry no basis field and are treated as
# unspecified-basis actuals for backward compatibility (``basis`` records this).
# ---------------------------------------------------------------------------

_GUIDANCE_BASES = frozenset({"guidance", "forecast", "forward", "outlook", "projected", "expected", "management_guidance", "guidance_outlook"})
_ACTUAL_BASES = frozenset({"actual", "actuals", "reported_actual", "trailing_actual", "issuer_reported_actual", "reported"})


def _is_guidance_basis(basis: str) -> bool:
    return basis in _GUIDANCE_BASES or basis.startswith("guidance") or basis.startswith("forecast")


def actual_observation(container: dict, key: str, *, aliases: tuple[str, ...] = ()) -> dict:
    """Resolve one input as an actual observation, never mistaking guidance for actuals.

    Accepts a plain number, a ``{"value": ..., "basis": ...}`` dict, or a plain
    value with a companion ``<key>_basis`` field. Guidance-basis values and
    ``<key>_guidance`` / ``guidance_<key>`` keys are reported with
    ``is_actual=False`` so callers can name the missing actual input.
    """
    container = container or {}
    guidance_present = any(k in container and container.get(k) is not None for k in (f"{key}_guidance", f"guidance_{key}"))
    for candidate in (key, *aliases):
        if candidate not in container or container.get(candidate) is None:
            continue
        raw = container.get(candidate)
        companion_basis = container.get(f"{candidate}_basis")
        if isinstance(raw, dict):
            basis = raw.get("basis") or raw.get("basis_type")
            value = raw.get("value")
        else:
            basis = "unspecified_legacy_plain" if companion_basis is None else companion_basis
            value = raw
        numeric = strict_float(value)
        guidance = any(isinstance(item, str) and _is_guidance_basis(item) for item in (basis, companion_basis))
        actual = basis in _ACTUAL_BASES if isinstance(basis, str) else False
        if not isinstance(raw, dict) and basis == "unspecified_legacy_plain":
            actual = True
        if isinstance(raw, dict) and companion_basis is not None and companion_basis != basis:
            actual = False
        return {
            "present": numeric is not None,
            "value": numeric,
            "basis": basis or "unverified",
            "is_actual": numeric is not None and actual and not guidance,
            "is_guidance": guidance and numeric is not None,
            "guidance_present": guidance_present or (guidance and numeric is not None),
            "source_key": candidate,
            "period_end": (raw.get("period_end") or raw.get("period")) if isinstance(raw, dict) else (container.get(f"{candidate}_period_end") or container.get(f"{candidate}_period")),
            "scope": raw.get("scope") if isinstance(raw, dict) else container.get(f"{candidate}_scope"),
        }
    return {
        "present": False,
        "value": None,
        "basis": "missing",
        "is_actual": False,
        "is_guidance": False,
        "guidance_present": guidance_present,
        "source_key": key,
        "period_end": None,
        "scope": None,
    }


def _observation_period_key(observation: dict) -> str | None:
    text = str(observation.get("period_end") or observation.get("period") or "").strip().lower()
    if not text:
        return None
    return text[:10] if len(text) >= 10 and text[4:5] == "-" else text


def _observation_scope_key(observation: dict) -> str | None:
    text = str(observation.get("scope") or "").strip().lower()
    return text or None


def _observations_compatible(left: dict, right: dict) -> bool:
    """True when period/scope metadata present on both sides agrees (absence is compatible)."""
    left_period, right_period = _observation_period_key(left), _observation_period_key(right)
    if left_period is not None and right_period is not None and left_period != right_period:
        return False
    left_scope, right_scope = _observation_scope_key(left), _observation_scope_key(right)
    return left_scope is None or right_scope is None or left_scope == right_scope


def _valid_affo_multiple(value) -> bool:
    numeric = strict_float(value)
    return numeric is not None and 0 < numeric <= 60


def _valid_cap_rate(value) -> bool:
    numeric = strict_float(value)
    return numeric is not None and 0 < numeric < 0.5


def reit_leg_contract(
    reit_inputs: dict,
    actuals: dict | None = None,
    *,
    affo_multiple: float | None = None,
    cap_rate: float | None = None,
    cap_rate_range: tuple[float, float] | list | None = None,
    claims: dict | None = None,
) -> dict:
    """Validated REIT input contract: AFFO leg and NAV leg judged independently.

    The AFFO leg requires an *actual* AFFO (issuer-reported actual, or actual
    FFO less sourced recurring capex) and a sourced multiple. The NAV leg is
    defensible only with *actual* NOI (not guidance, not an Adjusted-EBITDA
    proxy), a valid cap rate (or range) and a complete claims bridge. Guidance
    values never satisfy either leg; they are named in ``guidance_only_inputs``.
    """
    reit = dict(reit_inputs or {})
    actuals = dict(actuals or {})
    reported_affo = actual_observation(reit, "reported_affo", aliases=("actual_affo", "affo"))
    reported_ffo = actual_observation(reit, "reported_ffo", aliases=("actual_ffo", "ffo"))
    actual_noi = actual_observation(reit, "actual_noi", aliases=("noi",))
    net_income_obs = actual_observation(reit, "net_income_common")
    if not net_income_obs["present"]:
        net_income_obs = actual_observation(actuals, "net_income")
    depreciation_obs = actual_observation(reit, "depreciation_amortization", aliases=("other_depreciation",))
    if not depreciation_obs["present"]:
        depreciation_obs = actual_observation(actuals, "depreciation_amortization")
    recurring_capex = actual_observation(reit, "recurring_capex")
    adjusted_ebitda = actual_observation(reit, "adjusted_ebitda")

    guidance_only = [
        name
        for name, obs in (("actual_affo", reported_affo), ("actual_ffo", reported_ffo), ("actual_noi", actual_noi))
        if obs["is_guidance"] or (obs["guidance_present"] and not obs["is_actual"])
    ]
    if recurring_capex["is_guidance"] and not recurring_capex["is_actual"] and not reported_affo["is_actual"]:
        guidance_only.append("actual_recurring_capex")

    # Observations actually used by the AFFO leg, for period/scope compatibility.
    affo_base_obs = reported_affo if reported_affo["is_actual"] else (reported_ffo if reported_ffo["is_actual"] else net_income_obs)

    # --- AFFO leg ---
    affo_missing: list[str] = []
    ffo_resolved = reported_ffo["is_actual"] or (
        net_income_obs["is_actual"] and depreciation_obs["is_actual"] and (depreciation_obs["value"] or 0.0) > 0
    )
    if not _valid_affo_multiple(affo_multiple):
        affo_missing.append("affo_multiple")
    if not reported_ffo["is_actual"]:
        if reported_ffo["is_guidance"]:
            # Guidance FFO may still be derived from actual net income + depreciation.
            if not net_income_obs["is_actual"]:
                affo_missing.append("net_income_common")
            elif not depreciation_obs["is_actual"] or (depreciation_obs["value"] or 0.0) <= 0:
                affo_missing.append("depreciation_amortization")
        elif not net_income_obs["is_actual"]:
            affo_missing.append("net_income_common")
        elif not depreciation_obs["is_actual"] or (depreciation_obs["value"] or 0.0) <= 0:
            affo_missing.append("depreciation_amortization")
    if reported_affo["is_actual"] and reported_ffo["is_actual"] and not _observations_compatible(reported_affo, reported_ffo):
        affo_missing.append("affo_ffo_period_scope_mismatch")
    if not reported_ffo["is_actual"] and net_income_obs["is_actual"] and depreciation_obs["is_actual"] and not _observations_compatible(net_income_obs, depreciation_obs):
        affo_missing.append("depreciation_amortization_period_scope_mismatch")
    if not reported_affo["is_actual"]:
        if not recurring_capex["is_actual"]:
            # Derived AFFO deducts recurring capex only when it is an actual
            # observation; guidance capex is rejected by name, never subtracted.
            affo_missing.append("actual_recurring_capex" if (recurring_capex["is_guidance"] or reported_affo["is_guidance"]) else "recurring_capex")
        elif not _observations_compatible(affo_base_obs, recurring_capex):
            affo_missing.append("recurring_capex_period_scope_mismatch")
    affo_leg = {
        "applicable": not affo_missing and ffo_resolved,
        "missing_inputs": affo_missing,
        "reported_affo": reported_affo,
        "reported_ffo": reported_ffo,
        "net_income": net_income_obs,
        "depreciation_amortization": depreciation_obs,
        "recurring_capex": recurring_capex,
        "recurring_capex_present": recurring_capex["present"],
        "basis": "actual_guidance_distinguished",
    }

    # --- NAV leg ---
    nav_missing: list[str] = []
    cap_valid = _valid_cap_rate(cap_rate) or (
        cap_rate_range is not None
        and len(list(cap_rate_range)) == 2
        and all(_valid_cap_rate(v) for v in cap_rate_range)
    )
    if not cap_valid:
        nav_missing.append("noi_cap_rate")
    if claims is not None:
        for claim_key in ("excess_cash", "total_debt", "leases"):
            if claims.get(claim_key) is None:
                nav_missing.append(f"claims.{claim_key}")
        if claims.get("minority_interest") is None and "minority_interest" not in claims:
            nav_missing.append("claims.minority_interest")
    noi_defensible = actual_noi["is_actual"] and actual_noi["value"] is not None and actual_noi["value"] >= 0
    if not noi_defensible:
        nav_missing.append("actual_noi")
    elif claims is not None:
        claims_meta = {"period_end": claims.get("period_end") or claims.get("period"), "scope": claims.get("scope")}
        if (claims_meta["period_end"] or claims_meta["scope"]) and not _observations_compatible(actual_noi, claims_meta):
            nav_missing.append("claims_period_scope_mismatch")
    nav_proxy_only = not noi_defensible and adjusted_ebitda["present"] and not adjusted_ebitda["is_guidance"]
    nav_leg = {
        "applicable": noi_defensible and not nav_missing,
        "defensible": noi_defensible and not nav_missing,
        "missing_inputs": nav_missing,
        "actual_noi": actual_noi,
        "noi_basis": "actual_noi" if noi_defensible else ("adjusted_ebitda_proxy" if nav_proxy_only else None),
        "adjusted_ebitda": adjusted_ebitda,
        "cap_rate_valid": cap_valid,
    }

    missing_union = list(dict.fromkeys([*affo_missing, *[m for m in nav_missing if m != "actual_noi"], *[m for m in nav_missing if m == "actual_noi"]]))
    # The full (both-leg) result combines AFFO and NOI in one calculation, so
    # their period/scope metadata must agree when both are supplied. Each leg
    # remains independently usable when only one side carries metadata.
    cross_leg_compatible = not (
        affo_base_obs["is_actual"] and actual_noi["is_actual"] and not _observations_compatible(affo_base_obs, actual_noi)
    )
    return {
        "affo_leg": affo_leg,
        "nav_leg": nav_leg,
        "guidance_only_inputs": guidance_only,
        "missing_inputs": missing_union,
        "either_leg_applicable": affo_leg["applicable"] or nav_leg["applicable"],
        "cross_leg_compatible": cross_leg_compatible,
        "cross_leg_mismatch_inputs": [] if cross_leg_compatible else ["affo_noi_period_scope_mismatch"],
    }


def reit_ffo_affo(
    *,
    net_income: float,
    depreciation_amortization: float,
    gains_on_real_estate_sales: float = 0.0,
    recurring_capex: float = 0.0,
    straight_line_rent_adjustment: float = 0.0,
    other_adjustments: float = 0.0,
) -> dict:
    """Calculate FFO and AFFO with explicit adjustments."""
    ffo = _finite(net_income, "net_income") + _finite(depreciation_amortization, "depreciation_amortization") - _finite(gains_on_real_estate_sales, "gains_on_real_estate_sales")
    affo = ffo - _finite(recurring_capex, "recurring_capex") + _finite(straight_line_rent_adjustment, "straight_line_rent_adjustment") + _finite(other_adjustments, "other_adjustments")
    return {
        "ffo": ffo,
        "affo": affo,
        "adjustments": {
            "net_income": net_income,
            "depreciation_amortization": depreciation_amortization,
            "gains_on_real_estate_sales": gains_on_real_estate_sales,
            "recurring_capex": recurring_capex,
            "straight_line_rent_adjustment": straight_line_rent_adjustment,
            "other_adjustments": other_adjustments,
        },
    }


def reit_nav_affo(  # pylint: disable=too-many-arguments
    *,
    property_segments: list[dict],
    cash: float,
    other_assets: float,
    total_debt: float,
    leases: float,
    minority_interest: float,
    shares: float,
    net_income: float | None = None,
    depreciation_amortization: float | None = None,
    gains_on_real_estate_sales: float = 0.0,
    recurring_capex: float = 0.0,
    straight_line_rent_adjustment: float = 0.0,
    other_adjustments: float = 0.0,
    affo_multiple: float | None = None,
    occupancy: float | None = None,
    currency: str = "USD",
) -> dict:
    """REIT NAV (cap-rate) and AFFO-based valuation."""
    if not property_segments:
        raise ModelValidationError("REIT property_segments required")
    nav_assets = 0.0
    rows = []
    for segment in property_segments:
        noi = _finite(segment.get("noi"), "segment noi")
        cap_rate = _finite(segment.get("cap_rate"), "segment cap_rate")
        if noi < 0 or cap_rate <= 0 or cap_rate >= 0.5:
            raise ModelValidationError("segment NOI must be non-negative and cap rate within (0, 50%)")
        value = noi / cap_rate
        nav_assets += value
        rows.append({"name": segment.get("name", "segment"), "noi": noi, "cap_rate": cap_rate, "property_value": value})
    share_count = _finite(shares, "shares")
    if share_count <= 0:
        raise ModelValidationError("REIT shares must be positive")
    nav_equity = (
        nav_assets + _finite(cash, "cash") + _finite(other_assets, "other_assets") - _finite(total_debt, "total_debt") - _finite(leases, "leases") - _finite(minority_interest, "minority_interest")
    )
    nav_per_share = nav_equity / share_count
    if net_income is None or depreciation_amortization is None:
        # NAV-only use: no AFFO leg is computed (never fabricated from a proxy).
        ffo_affo = {
            "ffo": None,
            "affo": None,
            "adjustments": {
                "net_income": net_income,
                "depreciation_amortization": depreciation_amortization,
                "gains_on_real_estate_sales": gains_on_real_estate_sales,
                "recurring_capex": recurring_capex,
                "straight_line_rent_adjustment": straight_line_rent_adjustment,
                "other_adjustments": other_adjustments,
            },
        }
        affo_per_share = None
        affo_value = None
    else:
        ffo_affo = reit_ffo_affo(
            net_income=net_income,
            depreciation_amortization=depreciation_amortization,
            gains_on_real_estate_sales=gains_on_real_estate_sales,
            recurring_capex=recurring_capex,
            straight_line_rent_adjustment=straight_line_rent_adjustment,
            other_adjustments=other_adjustments,
        )
        affo_per_share = ffo_affo["affo"] / share_count
        affo_value = ffo_affo["affo"] * _finite(affo_multiple, "affo_multiple") if affo_multiple is not None else None
    if affo_multiple is not None and affo_multiple <= 0:
        raise ModelValidationError("affo_multiple must be positive")
    checks = []
    if occupancy is not None:
        checks.append({"name": "occupancy_check", "passed": occupancy >= 0.85, "severity": "warning", "message": f"Portfolio occupancy {occupancy:.1%}"})
    if recurring_capex < 0:
        raise ModelValidationError("recurring capex cannot be negative")
    return {
        "model": "reit_nav_affo",
        "currency": currency,
        "segments": rows,
        "gross_property_value": nav_assets,
        "nav_bridge": {"cash": cash, "other_assets": other_assets, "total_debt": total_debt, "leases": leases, "minority_interest": minority_interest},
        "nav_equity_value": nav_equity,
        "nav_per_share": nav_per_share,
        "ffo_affo": ffo_affo,
        "affo_per_share": affo_per_share,
        "affo_valuation": {"multiple": affo_multiple, "equity_value": affo_value, "value_per_share": (affo_value / share_count) if affo_value is not None else None},
        "checks": checks,
        "limitations": [
            "Cap rates and NOI must match geography/property type and be dated; AFFO adjustments (straight-line rent, recurring capex, gains) must be reconciled to issuer disclosures; occupancy/tenant concentration/lease resets and refinancing risk require separate assessment."
        ],
    }


def commodity_normalized_cycle(  # pylint: disable=unused-argument
    *,
    normalized_volume: float,
    normalized_price: float,
    normalized_unit_cost: float,
    royalty_rate: float,
    sustaining_capex: float,
    tax_rate: float,
    discount_rate: float,
    horizon: int = 5,
    net_debt_claims: dict | None = None,
    shares: float = 1.0,
    price_history_range: tuple[float, float] | None = None,
    currency: str = "USD",
) -> dict:
    """Normalized mid-cycle commodity producer economics with explicit sustaining capex and royalty."""
    volume = _finite(normalized_volume, "normalized_volume")
    price = _finite(normalized_price, "normalized_price")
    cost = _finite(normalized_unit_cost, "normalized_unit_cost")
    royalty = _finite(royalty_rate, "royalty_rate")
    sustaining = _finite(sustaining_capex, "sustaining_capex")
    tax = _finite(tax_rate, "tax_rate")
    rate = _finite(discount_rate, "discount_rate")
    if volume <= 0 or price <= 0 or cost < 0:
        raise ModelValidationError("volume/price must be positive and unit cost non-negative")
    if not 0 <= royalty <= 1 or not 0 <= tax <= 1:
        raise ModelValidationError("royalty and tax rates must be between 0 and 1")
    if rate <= 0 or sustaining < 0:
        raise ModelValidationError("discount rate must be positive and sustaining capex non-negative")
    if price_history_range and (price < price_history_range[0] or price > price_history_range[1]):
        raise ModelValidationError("normalized price outside declared historical range")
    revenue = volume * price
    royalty_cost = revenue * royalty
    operating_cost = volume * cost
    ebitda = revenue - royalty_cost - operating_cost
    ebit = ebitda - sustaining  # sustaining capex/depletion proxy for normal cycle
    taxes = max(0.0, ebit) * tax
    normalized_fcff = ebit - taxes
    if normalized_fcff <= 0:
        raise ModelValidationError("normalized commodity economics produce non-positive FCFF")
    # Perpetual normalized cash flow with zero real growth; finite horizon option uses same normalized cash flow.
    value = normalized_fcff / rate
    claims = net_debt_claims or {}
    equity = value - _finite(claims.get("net_debt", 0.0), "net_debt")
    per_share = equity / _finite(shares, "shares")
    return {
        "model": "commodity_normalized_cycle",
        "currency": currency,
        "revenue": revenue,
        "royalty_cost": royalty_cost,
        "operating_cost": operating_cost,
        "ebitda": ebitda,
        "sustaining_capex": sustaining,
        "ebit": ebit,
        "taxes": taxes,
        "normalized_fcff": normalized_fcff,
        "enterprise_value": value,
        "equity_value": equity,
        "value_per_share": per_share,
        "checks": [
            {
                "name": "normalized_price_in_history",
                "passed": price_history_range is None or price_history_range[0] <= price <= price_history_range[1],
                "message": "Normalized price checked against declared historical range",
            },
            {"name": "positive_normalized_fcff", "passed": normalized_fcff > 0, "message": "Normalized cycle FCFF positive"},
        ],
        "limitations": [
            "Mid-cycle price/cost, royalty/tax terms, sustaining capex and cost-rank assumption must be evidence-based; cyclical peak/trough valuation and reserve depletion are not captured by a perpetual normalized FCFF."
        ],
    }


def finite_resource_valuation(
    *,
    production_schedule: list[float],
    price_path: list[float],
    unit_operating_cost: list[float],
    royalty_rate: float,
    sustaining_capex_per_unit: float,
    closure_cost: float,
    tax_rate: float,
    discount_rate: float,
    net_debt: float = 0.0,
    shares: float = 1.0,
    currency: str = "USD",
) -> dict:
    """Finite-resource asset DCF: discount asset production until depletion with closure cost and no terminal growth."""
    horizon = len(production_schedule)
    if horizon < 1:
        raise ModelValidationError("production schedule required")
    prices = _path(price_path, horizon, "price_path")
    costs = _path(unit_operating_cost, horizon, "unit_operating_cost")
    rate = _finite(discount_rate, "discount_rate")
    tax = _finite(tax_rate, "tax_rate")
    royalty = _finite(royalty_rate, "royalty_rate")
    sustaining_unit = _finite(sustaining_capex_per_unit, "sustaining_capex_per_unit")
    if rate <= 0 or not 0 <= tax <= 1 or not 0 <= royalty <= 1 or sustaining_unit < 0:
        raise ModelValidationError("invalid discount/tax/royalty/sustaining parameters")
    rows = []
    pv = 0.0
    for year, volume in enumerate(production_schedule, start=1):
        volume_value = _finite(volume, f"production year {year}")
        if volume_value < 0:
            raise ModelValidationError("production cannot be negative")
        revenue = volume_value * prices[year - 1]
        royalty_cost = revenue * royalty
        opex = volume_value * costs[year - 1]
        capex = volume_value * sustaining_unit
        ebit = revenue - royalty_cost - opex - capex
        taxes = max(0.0, ebit) * tax
        cash_flow = ebit - taxes
        pv_cf = cash_flow / ((1.0 + rate) ** year)
        pv += pv_cf
        rows.append(
            {
                "year": year,
                "volume": volume_value,
                "price": prices[year - 1],
                "revenue": revenue,
                "opex": opex,
                "sustaining_capex": capex,
                "ebit": ebit,
                "taxes": taxes,
                "cash_flow": cash_flow,
                "pv": pv_cf,
            }
        )
    closure_pv = -_finite(closure_cost, "closure_cost") / ((1.0 + rate) ** horizon)
    asset_value = pv + closure_pv
    equity = asset_value - _finite(net_debt, "net_debt")
    return {
        "model": "finite_resource_valuation",
        "currency": currency,
        "rows": rows,
        "pv_operating_cash_flows": pv,
        "pv_closure_cost": closure_pv,
        "asset_value": asset_value,
        "equity_value": equity,
        "value_per_share": equity / _finite(shares, "shares"),
        "checks": [
            {"name": "finite_depletion_no_terminal_growth", "passed": True, "message": "Production schedule depletes resource; no terminal growth applied"},
            {"name": "closure_cost_included", "passed": True, "message": "Closure cost discounted at depletion"},
        ],
        "limitations": [
            "Requires reserve report, depletion schedule, cost rank and closure estimates; finite-resource model is experimental until reserve data are reconciled; exploration upside excluded."
        ],
    }


def high_growth_valuation(  # pylint: disable=too-many-arguments,too-many-locals
    *,
    actuals: dict,
    horizon: int,
    revenue_growth: list[float],
    gross_margin: list[float],
    operating_expense_pct_revenue: list[float],
    cash_tax_rate: float,
    dep_amort_pct_revenue: float,
    capex_pct_revenue: float,
    nwc_pct_incremental_revenue: float,
    wacc: float,
    terminal_growth: float,
    terminal_margin: float,
    claims: dict,
    funding_rounds: list[dict] | None = None,
    minimum_cash: float = 0.0,
    currency: str = "USD",
) -> dict:
    """High-growth or loss-making valuation with operating leverage, funding need and dilution."""
    growth_path = _path(revenue_growth, horizon, "revenue_growth")
    expense_path = _path(operating_expense_pct_revenue, horizon, "operating_expense_pct_revenue")
    margin_path = []
    for year in range(horizon):
        margin = gross_margin[year] if isinstance(gross_margin, (list, tuple)) else gross_margin
        margin = _finite(margin, "gross_margin") - float(expense_path[year])
        if margin <= -2 or margin >= 1:
            raise ModelValidationError("derived operating margin outside feasible bounds")
        margin_path.append(margin)
    # terminal margin fades from final forecast margin to terminal margin by adding an extra normalized terminal year
    assumptions = [
        {"assumption_id": "growth", "metric": "revenue_growth", "values": growth_path, "provenance": "independent_forecast", "rationale": "growth path"},
        {"assumption_id": "margin", "metric": "ebit_margin", "values": margin_path, "provenance": "independent_forecast", "rationale": "operating leverage path"},
        {"assumption_id": "tax", "metric": "cash_tax_rate", "values": [cash_tax_rate], "provenance": "independent_forecast", "rationale": "tax rate"},
        {"assumption_id": "da", "metric": "dep_amort_pct_revenue", "values": [dep_amort_pct_revenue], "provenance": "independent_forecast", "rationale": "D&A ratio"},
        {"assumption_id": "capex", "metric": "capex_pct_revenue", "values": [capex_pct_revenue], "provenance": "independent_forecast", "rationale": "capex ratio"},
        {"assumption_id": "nwc", "metric": "nwc_pct_incremental_revenue", "values": [nwc_pct_incremental_revenue], "provenance": "independent_forecast", "rationale": "NWC ratio"},
    ]
    forecast = build_fcff_forecast(actuals, assumptions, horizon=horizon, scenario="high_growth", recognize_loss_tax_benefit=False, sbc_addback=False)
    rows = forecast["rows"]
    cumulative = 0.0
    minimum_cumulative = 0.0
    for row in rows:
        cumulative += float(row["fcff"])
        minimum_cumulative = min(minimum_cumulative, cumulative)
    funding_need = max(0.0, -minimum_cumulative + float(minimum_cash))
    rounds = funding_rounds or []
    funding_supplied = sum(float(item.get("amount", 0.0)) for item in rounds)
    new_shares = 0.0
    funding_checks = []
    for index, item in enumerate(rounds):
        amount = float(item.get("amount", 0.0))
        price = float(item.get("price_per_share", 0.0))
        if amount <= 0 or price <= 0:
            raise ModelValidationError("funding rounds require positive amount and price_per_share")
        new_shares += amount / price
        funding_checks.append({"round": index + 1, "amount": amount, "price_per_share": price, "new_shares": amount / price, "year": item.get("year", 1)})
    if funding_need > funding_supplied + 1e-6:
        return {
            "model": "high_growth_valuation",
            "currency": currency,
            "applicable": False,
            "refusal_reasons": [f"funding_gap_unresolved: need {funding_need:.2f}, supplied {funding_supplied:.2f}"],
            "funding_need": funding_need,
            "funding_supplied": funding_supplied,
            "rows": rows,
        }
    wacc_value = _finite(wacc, "wacc")
    growth = _finite(terminal_growth, "terminal_growth")
    validate_discount_rates(wacc_value, growth)
    if not 0 < _finite(terminal_margin, "terminal_margin") <= 1:
        raise ModelValidationError("terminal_margin must be inside (0,1]")
    final_revenue = float(rows[-1]["adjusted_revenue"])
    normalized_ebit = final_revenue * (1.0 + growth) * float(terminal_margin)
    normalized_nopat = normalized_ebit * (1.0 - float(cash_tax_rate))
    normalized_da = final_revenue * (1.0 + growth) * float(dep_amort_pct_revenue)
    normalized_capex = final_revenue * (1.0 + growth) * float(capex_pct_revenue)
    normalized_nwc = final_revenue * growth * float(nwc_pct_incremental_revenue)
    terminal_fcff = normalized_nopat + normalized_da - normalized_capex - normalized_nwc
    if terminal_fcff <= 0:
        return {
            "model": "high_growth_valuation",
            "currency": currency,
            "applicable": False,
            "refusal_reasons": ["terminal_fcff_non_positive_at_mature_margin"],
            "rows": rows,
            "funding_need": funding_need,
            "funding_supplied": funding_supplied,
        }
    factors = [(1.0 + wacc_value) ** year for year in range(1, horizon + 1)]
    pv_explicit = sum(float(row["fcff"]) / factor for row, factor in zip(rows, factors, strict=True))
    terminal_value = terminal_fcff / (wacc_value - growth)
    pv_terminal = terminal_value / factors[-1]
    enterprise_value = pv_explicit + pv_terminal
    existing_shares = float(claims.get("diluted_shares", 1.0))
    if existing_shares <= 0:
        raise ModelValidationError("diluted shares must be positive")
    equity_value = equity_bridge(enterprise_value, claims, include_preferred_stock=False)
    final_shares = existing_shares + new_shares
    per_share = equity_value / final_shares
    return {
        "model": "high_growth_valuation",
        "currency": currency,
        "rows": rows,
        "funding_need": funding_need,
        "funding_supplied": funding_supplied,
        "funding_rounds": funding_checks,
        "new_shares_from_funding": new_shares,
        "existing_shares": existing_shares,
        "final_shares": final_shares,
        "terminal_fcff": terminal_fcff,
        "pv_explicit_fcff": pv_explicit,
        "terminal_value": terminal_value,
        "pv_terminal_value": pv_terminal,
        "enterprise_value": enterprise_value,
        "equity_value": equity_value,
        "value_per_share": per_share,
        "terminal_value_share": pv_terminal / enterprise_value if enterprise_value else None,
        "checks": [
            {"name": "funding_gap_covered", "passed": funding_need <= funding_supplied + 1e-6, "message": f"Funding need {funding_need:.2f} covered by {funding_supplied:.2f}"},
            {"name": "dilution_modeled", "passed": funding_need <= 0 or new_shares > 0, "message": "New shares computed for funding rounds"},
            {"name": "terminal_fcff_positive", "passed": terminal_fcff > 0, "message": "Terminal FCFF positive at mature margin"},
        ],
        "limitations": [
            "Requires explicit path to mature margins, funding amount/price/dilution and cash runway; loss tax benefits are not recognized unless separately supported; funding need assumes cash shortfall funded at stated round price."
        ],
    }


def insurer_valuation(  # pylint: disable=unused-argument
    *,
    book_value_common_equity: float,
    shares: float,
    normalized_roe: float,
    cost_of_equity: float,
    growth: float,
    combined_ratio: float | None = None,
    reserve_development_ratio: float | None = None,
    solvency_ratio: float | None = None,
    minimum_solvency_ratio: float = 1.5,
    payout_ratio: float = 0.5,
    currency: str = "USD",
) -> dict:
    """Insurer equity valuation using normalized earnings/distributable surplus with insurance-specific checks."""
    bv = _finite(book_value_common_equity, "book_value_common_equity")
    coe = _finite(cost_of_equity, "cost_of_equity")
    g = _finite(growth, "growth")
    roe = _finite(normalized_roe, "normalized_roe")
    if bv <= 0 or shares <= 0 or coe <= g:
        raise ModelValidationError("positive book value/shares and cost of equity > growth required")
    checks = []
    if combined_ratio is not None:
        checks.append({"name": "underwriting_profitability", "passed": combined_ratio < 1.0, "severity": "warning", "message": f"Combined ratio {combined_ratio:.2%}"})
    if reserve_development_ratio is not None:
        checks.append(
            {"name": "reserve_development", "passed": reserve_development_ratio <= 0.02, "severity": "warning", "message": f"Adverse reserve development ratio {reserve_development_ratio:.2%}"}
        )
    if solvency_ratio is not None:
        checks.append({"name": "solvency_ratio", "passed": solvency_ratio >= minimum_solvency_ratio, "message": f"Solvency ratio {solvency_ratio:.2f} vs minimum {minimum_solvency_ratio:.2f}"})
    value = bv * (roe - g) / (coe - g)
    if value <= 0:
        checks.append({"name": "positive_equity_value", "passed": False, "message": "Normalized ROE below growth produces non-positive equity value"})
    return {
        "model": "insurer_valuation",
        "currency": currency,
        "book_value_common_equity": bv,
        "normalized_roe": roe,
        "cost_of_equity": coe,
        "growth": g,
        "justified_pb_multiple": (roe - g) / (coe - g),
        "equity_value": value,
        "value_per_share": value / shares,
        "checks": checks,
        "limitations": [
            "Experimental/awaiting data: requires reserve triangle, solvency capital, combined ratio and investment yield reconciliation; distributable surplus and regulatory constraints may reduce equity value versus book/ROE model."
        ],
    }


def managed_care_valuation(
    *,
    segments: list[dict],
    consolidated_book_value_common_equity: float,
    eliminations: dict | float | None = None,
    regulated_capital: dict | None = None,
    medical_loss_ratio: float | None = None,
    shares: float | None = None,
    segment_reconciliation_tolerance: float = 0.02,
    currency: str = "USD",
) -> dict:
    """Managed-care valuation from reconciled segment scopes (WP3; sign-off withheld).

    Domain decision (WP3 release gate): a standalone consolidated book/ROE
    (justified P/B) calculation is NOT an accepted managed-care method. Value,
    when segment equity values are supplied, is built only from scoped
    underwriting/services segments whose book values reconcile to the
    consolidated book equity after explicit eliminations, with explicit
    regulated-capital inputs. Enterprise-value segments become equity only
    after an explicit local net-claims bridge. Without segment equity values
    the result is a reconciliation-only diagnostic (``equity_value`` is None).
    This is never the P&C insurer template.
    """
    if not segments:
        raise ModelValidationError("managed_care segments required: underwriting and services segment scopes with book values")
    consolidated = _finite(consolidated_book_value_common_equity, "consolidated_book_value_common_equity")
    if eliminations is None:
        raise ModelValidationError("managed_care eliminations required (explicit book/equity amounts, 0.0 allowed when verified)")
    if isinstance(eliminations, dict):
        missing_elim = [k for k in ("book_amount", "equity_amount") if eliminations.get(k) is None]
        if missing_elim:
            raise ModelValidationError(f"managed_care eliminations incomplete: missing {', '.join(missing_elim)}")
        eliminations_book = _finite(eliminations["book_amount"], "eliminations.book_amount")
        eliminations_equity = _finite(eliminations["equity_amount"], "eliminations.equity_amount")
    else:
        eliminations_book = _finite(eliminations, "eliminations")
        eliminations_equity = eliminations_book
    if not isinstance(regulated_capital, dict) or not regulated_capital:
        raise ModelValidationError("managed_care regulated_capital required (explicit available/required or ratio/minimum)")
    reg_available = regulated_capital.get("available")
    reg_required = regulated_capital.get("required")
    reg_ratio = regulated_capital.get("ratio")
    reg_minimum = regulated_capital.get("minimum")
    if reg_available is not None and reg_required is not None:
        reg_ratio_value = _finite(reg_available, "regulated_capital.available") / _finite(reg_required, "regulated_capital.required") if _finite(reg_required, "regulated_capital.required") else None
        reg_passed = reg_ratio_value is not None and reg_ratio_value >= 1.0
    elif reg_ratio is not None and reg_minimum is not None:
        reg_ratio_value = _finite(reg_ratio, "regulated_capital.ratio")
        reg_passed = reg_ratio_value >= _finite(reg_minimum, "regulated_capital.minimum")
    else:
        raise ModelValidationError("managed_care regulated_capital incomplete: supply available+required or ratio+minimum")

    checks: list[dict] = []
    missing_inputs: list[str] = []
    kinds_present: set[str] = set()
    book_total = 0.0
    segment_rows: list[dict] = []
    owned_equity_total = 0.0
    all_segments_valued = True
    for segment in segments:
        if not isinstance(segment, dict):
            raise ModelValidationError("managed_care segment must be a mapping with name/kind/scope/book_value")
        name = str(segment.get("name") or "").strip()
        kind = str(segment.get("kind") or "").strip().lower()
        scope = str(segment.get("scope") or "").strip()
        if not name or kind not in {"underwriting", "services", "other"} or not scope:
            raise ModelValidationError(f"managed_care segment {name or '<unnamed>'} requires name, kind (underwriting|services|other) and verified scope")
        kinds_present.add(kind)
        book_value = _finite(segment.get("book_value"), f"segment {name} book_value")
        book_total += book_value
        row: dict = {"name": name, "kind": kind, "scope": scope, "book_value": book_value, "equity_value": None, "basis": segment.get("basis")}
        raw_value = segment.get("value")
        basis = str(segment.get("basis") or "")
        if raw_value is None and basis:
            raise ModelValidationError(f"managed_care segment {name} basis supplied without value")
        if raw_value is not None:
            if basis not in {"enterprise_value", "equity_value"}:
                raise ModelValidationError(f"managed_care segment {name} value requires basis enterprise_value|equity_value")
            ownership = segment.get("ownership")
            try:
                ownership_value = float(ownership)
            except (TypeError, ValueError):
                raise ModelValidationError(f"managed_care segment {name} value requires explicit ownership in (0,1]") from None
            if not 0 < ownership_value <= 1:
                raise ModelValidationError(f"managed_care segment {name} ownership must be in (0,1]")
            segment_value = _finite(raw_value, f"segment {name} value")
            if basis == "equity_value":
                if segment.get("subsidiary_debt_reflected") is not True and segment.get("debt_reflected") is not True:
                    raise ModelValidationError(f"managed_care segment {name} equity value requires subsidiary_debt_reflected=true")
                equity_value = segment_value
            else:
                bridge = segment.get("local_net_claims")
                if not isinstance(bridge, dict):
                    raise ModelValidationError(f"managed_care segment {name} enterprise value requires explicit local_net_claims bridge before becoming equity")
                bridge_missing = [k for k in ("excess_cash", "total_debt", "leases", "minority_interest") if bridge.get(k) is None]
                if bridge_missing:
                    raise ModelValidationError(f"managed_care segment {name} local_net_claims incomplete: missing {', '.join(bridge_missing)}")
                equity_value = (
                    segment_value
                    + _finite(bridge["excess_cash"], f"segment {name} local excess_cash")
                    - _finite(bridge["total_debt"], f"segment {name} local total_debt")
                    - _finite(bridge["leases"], f"segment {name} local leases")
                    - _finite(bridge["minority_interest"], f"segment {name} local minority_interest")
                )
                row["local_net_claims"] = bridge
            row["equity_value"] = equity_value
            row["ownership"] = ownership_value
            row["owned_equity_value"] = equity_value * ownership_value
            owned_equity_total += equity_value * ownership_value
        else:
            all_segments_valued = False
        segment_rows.append(row)
    if "underwriting" not in kinds_present or "services" not in kinds_present:
        missing_kinds = [k for k in ("underwriting", "services") if k not in kinds_present]
        raise ModelValidationError(f"managed_care segment kinds incomplete: missing {', '.join(missing_kinds)} segment scope(s)")

    reconciled_book = book_total - eliminations_book
    gap = reconciled_book - consolidated
    reconciliation_passed = consolidated <= 0 and abs(gap) <= 1e-9 or (consolidated != 0 and abs(gap) <= abs(consolidated) * segment_reconciliation_tolerance)
    reconciliation = {
        "segment_book_total": book_total,
        "eliminations_book": eliminations_book,
        "consolidated": consolidated,
        "gap": gap,
        "tolerance": segment_reconciliation_tolerance,
        "passed": reconciliation_passed,
    }
    checks.append({
        "name": "segment_book_reconciliation_to_consolidated",
        "passed": reconciliation_passed,
        "severity": "warning" if not reconciliation_passed else "info",
        "message": f"Segment book {book_total:.3f} - eliminations {eliminations_book:.3f} vs consolidated {consolidated:.3f} (gap {gap:.3f})",
    })
    if not reconciliation_passed:
        raise ModelValidationError(
            f"managed_care_segment_reconciliation_failed: segment book values less eliminations {reconciled_book:.3f} "
            f"does not reconcile to consolidated book equity {consolidated:.3f}"
        )
    checks.append({
        "name": "regulated_capital",
        "passed": bool(reg_passed),
        "message": f"Regulated capital ratio {reg_ratio_value:.4f}" if reg_ratio_value is not None else "Regulated capital inputs supplied",
    })
    if medical_loss_ratio is not None:
        mlr = _finite(medical_loss_ratio, "medical_loss_ratio")
        checks.append({"name": "medical_loss_ratio", "passed": mlr < 1.0, "severity": "warning", "message": f"Medical loss ratio {mlr:.1%}"})
    else:
        missing_inputs.append("medical_loss_ratio")
        checks.append({"name": "medical_loss_ratio", "passed": False, "severity": "warning", "status": "not_provided", "message": "Medical loss/care ratio not provided"})

    equity_value = owned_equity_total - eliminations_equity if all_segments_valued else None
    if not all_segments_valued:
        missing_inputs.append("segment_equity_values")
    value_per_share = None
    if equity_value is not None and shares is not None:
        value_per_share = equity_value / _finite(shares, "shares")
    return {
        "model": "managed_care_valuation",
        "currency": currency,
        "segments": segment_rows,
        "segment_reconciliation": reconciliation,
        "regulated_capital": {**dict(regulated_capital), "computed_ratio": reg_ratio_value, "passed": bool(reg_passed)},
        "eliminations": {"book_amount": eliminations_book, "equity_amount": eliminations_equity},
        "all_segments_valued": all_segments_valued,
        "equity_value": equity_value,
        "value_per_share": value_per_share,
        "missing_inputs": missing_inputs,
        "checks": checks,
        "limitations": [
            "Diagnostic pending domain sign-off (production sign-off withheld): segment scopes, eliminations/intercompany treatment (services operations), "
            "regulated-capital distributability and medical-cost normalization require independent domain approval before authoritative use. "
            "A standalone consolidated book/ROE multiple is not used."
        ],
    }

def regulated_utility_valuation(
    *,
    rab_opening: float,
    capex_path: list[float],
    depreciation_path: list[float],
    allowed_return: float,
    regulatory_lag_years: int,
    disallowance_rate: float,
    opex: float,
    tax_rate: float,
    wacc: float,
    terminal_growth: float,
    net_debt: float,
    shares: float,
    currency: str = "USD",
) -> dict:
    """RAB-based regulated utility valuation with regulatory lag and disallowance."""
    rab = _finite(rab_opening, "rab_opening")
    horizon = len(capex_path)
    if horizon < 1:
        raise ModelValidationError("capex path required")
    capex = [float(item) for item in capex_path]
    depreciation = _path(depreciation_path, horizon, "depreciation_path")
    allowed = _finite(allowed_return, "allowed_return")
    rate = _finite(wacc, "wacc")
    g = _finite(terminal_growth, "terminal_growth")
    validate_discount_rates(rate, g)
    tax = _finite(tax_rate, "tax_rate")
    if regulatory_lag_years < 0 or not 0 <= disallowance_rate <= 0.5:
        raise ModelValidationError("invalid regulatory lag or disallowance")
    if rab <= 0 or shares <= 0:
        raise ModelValidationError("RAB and shares must be positive")
    _finite(opex, "opex")
    rab_history = [rab]
    for year in range(horizon):
        rab = rab + capex[year] - depreciation[year] - capex[year] * disallowance_rate
        rab_history.append(rab)
    rows = []
    pv_fcff = 0.0
    for year in range(horizon):
        base_year = max(0, year - regulatory_lag_years)
        rate_base = rab_history[base_year]
        allowed_profit = allowed * rate_base
        taxes = max(0.0, allowed_profit - depreciation[year]) * tax
        fcff = allowed_profit - taxes + depreciation[year] - capex[year]
        discount = 1.0 / ((1.0 + rate) ** (year + 1))
        pv_fcff += fcff * discount
        rows.append(
            {
                "year": year + 1,
                "rab_close": rab_history[year + 1],
                "rate_base": rate_base,
                "allowed_profit": allowed_profit,
                "taxes": taxes,
                "depreciation": depreciation[year],
                "capex": capex[year],
                "fcff": fcff,
                "pv_fcff": fcff * discount,
            }
        )
    terminal_rab = rab_history[-1]
    terminal_fcff = allowed * terminal_rab * (1.0 - tax)
    if terminal_fcff <= 0:
        raise ModelValidationError("terminal regulated FCFF must be positive")
    terminal_value = terminal_fcff / (rate - g)
    pv_terminal = terminal_value / ((1.0 + rate) ** horizon)
    enterprise_value = pv_fcff + pv_terminal
    equity_value = enterprise_value - _finite(net_debt, "net_debt")
    return {
        "model": "regulated_utility_valuation",
        "currency": currency,
        "rows": rows,
        "terminal_value": terminal_value,
        "pv_terminal_value": pv_terminal,
        "enterprise_value": enterprise_value,
        "equity_value": equity_value,
        "value_per_share": equity_value / shares,
        "checks": [
            {"name": "rab_rollforward", "passed": rab_history[-1] > 0, "message": "RAB roll-forward with capex, depreciation and disallowance"},
            {"name": "regulatory_lag_applied", "passed": True, "message": f"Allowed profit uses rate base lagged {regulatory_lag_years} years"},
        ],
        "limitations": [
            "Experimental/awaiting data: requires regulatory order, allowed WACC/return, RAB and capex/rate-base treatment, disallowance history and regulatory lag; terminal value assumes allowed return earned in perpetuity on closing RAB."
        ],
    }


def project_finance_valuation(
    *,
    capex: list[float],
    revenue: list[float],
    operating_cost: list[float],
    depreciation: list[float],
    tax_rate: float,
    debt_amount: float,
    debt_rate: float,
    debt_repayment: list[float],
    discount_rate: float,
    target_dscr: float = 1.2,
    contingency: float = 0.0,
    currency: str = "USD",
) -> dict:
    """Project finance equity cash flow, DSCR and NPV model."""
    horizon = len(revenue)
    if horizon < 1 or len(capex) != horizon or len(operating_cost) != horizon or len(depreciation) != horizon:
        raise ModelValidationError("project schedules must have equal non-zero length")
    rate = _finite(discount_rate, "discount_rate")
    tax = _finite(tax_rate, "tax_rate")
    if rate <= 0 or not 0 <= tax <= 1:
        raise ModelValidationError("invalid discount/tax rate")
    initial_debt = _finite(debt_amount, "debt_amount")
    debt_rate_value = _finite(debt_rate, "debt_rate")
    if initial_debt < 0 or debt_rate_value < 0:
        raise ModelValidationError("debt amount/rate invalid")
    repayments = _path(debt_repayment, horizon, "debt_repayment")
    debt_balance = initial_debt
    construction = True
    rows = []
    pv_equity = 0.0
    pv_project = 0.0
    min_dscr = float("inf")
    dscr_breaches = []
    for year in range(horizon):
        ebit = revenue[year] - operating_cost[year] - depreciation[year]
        taxes = max(0.0, ebit) * tax
        project_fcff = ebit - taxes + depreciation[year] - capex[year] - (contingency if year == 0 else 0.0)
        is_construction = construction and revenue[year] == 0 and capex[year] > 0
        if is_construction:
            # Debt is drawn/funded for operations after construction; DSCR not applicable to construction period.
            interest = 0.0
            principal = 0.0
            debt_service = 0.0
            dscr = None
        else:
            construction = False
            interest = debt_balance * debt_rate_value
            principal = min(debt_balance, repayments[year])
            debt_service = interest + principal
            cash_available_debt_service = ebit + depreciation[year] - capex[year] - taxes
            dscr = cash_available_debt_service / debt_service if debt_service > 0 else None
            if dscr is not None:
                min_dscr = min(min_dscr, dscr)
                if dscr < target_dscr:
                    dscr_breaches.append({"year": year + 1, "dscr": dscr, "target": target_dscr})
            debt_balance -= principal
        equity_cash_flow = project_fcff - debt_service
        pv_project += project_fcff / ((1.0 + rate) ** (year + 1))
        pv_equity += equity_cash_flow / ((1.0 + rate) ** (year + 1))
        rows.append(
            {
                "year": year + 1,
                "construction_period": is_construction,
                "ebit": ebit,
                "taxes": taxes,
                "project_fcff": project_fcff,
                "interest": interest,
                "principal": principal,
                "debt_service": debt_service,
                "dscr": dscr,
                "equity_cash_flow": equity_cash_flow,
            }
        )
    if dscr_breaches:
        return {
            "model": "project_finance_valuation",
            "currency": currency,
            "applicable": False,
            "refusal_reasons": [f"dscr_below_target:{dscr_breaches[0]['year']}:{dscr_breaches[0]['dscr']:.2f}<{target_dscr:.2f}"],
            "rows": rows,
        }
    return {
        "model": "project_finance_valuation",
        "currency": currency,
        "rows": rows,
        "project_npv": pv_project,
        "equity_npv": pv_equity,
        "minimum_dscr": min_dscr,
        "target_dscr": target_dscr,
        "checks": [
            {"name": "dscr_minimum_met", "passed": not dscr_breaches, "message": f"Minimum DSCR {min_dscr:.2f} vs target {target_dscr:.2f}"},
            {"name": "debt_fully_repaid", "passed": debt_balance <= max(1e-6, initial_debt * 0.001), "message": f"Ending debt balance {debt_balance:.3f}"},
        ],
        "limitations": [
            "Requires construction schedule, offtake/price contract, operating costs, debt term/Sculpting, reserves and contingency; project equity sponsors may require IRR/hurdle and refinancing scenarios."
        ],
    }


def distressed_recovery_valuation(
    *,
    recovery_value: float,
    recovery_value_low: float | None = None,
    recovery_value_high: float | None = None,
    cash: float = 0.0,
    administrative_claims: float = 0.0,
    secured_claims: list[dict] | None = None,
    priority_unsecured_claims: list[dict] | None = None,
    unsecured_claims: list[dict] | None = None,
    subordinated_claims: list[dict] | None = None,
    shares: float = 1.0,
    currency: str = "USD",
) -> dict:
    """Recovery waterfall for distressed companies by claim priority; supports zero-equity case."""
    value = _finite(recovery_value, "recovery_value")
    if value < 0:
        raise ModelValidationError("recovery_value cannot be negative")
    pools = value + _finite(cash, "cash")
    waterfall = []
    remaining = pools
    for priority, claims in (
        ("administrative", [{"name": "administrative", "claim": administrative_claims}]),
        ("secured", secured_claims or []),
        ("priority_unsecured", priority_unsecured_claims or []),
        ("unsecured", unsecured_claims or []),
        ("subordinated", subordinated_claims or []),
    ):
        for claim in claims:
            claim_value = _finite(claim.get("claim", 0.0), "claim")
            if claim_value < 0:
                raise ModelValidationError("claim cannot be negative")
            recovery = min(remaining, claim_value) if claim_value > 0 else 0.0
            remaining -= recovery
            waterfall.append(
                {
                    "priority": priority,
                    "claim": claim.get("name", priority),
                    "claim_amount": claim_value,
                    "recovery": recovery,
                    "recovery_rate": recovery / claim_value if claim_value else None,
                    "shortfall": claim_value - recovery,
                }
            )
    equity_recovery = max(0.0, remaining)
    per_share = equity_recovery / _finite(shares, "shares") if shares > 0 else 0.0
    range_values = [v for v in (recovery_value_low, recovery_value_high) if v is not None]
    return {
        "model": "distressed_recovery_valuation",
        "currency": currency,
        "recovery_value": value,
        "cash": cash,
        "waterfall": waterfall,
        "equity_recovery": equity_recovery,
        "value_per_share": per_share,
        "equity_impaired_zero_case": equity_recovery <= 0,
        "recovery_range": [min([value, *range_values]), max([value, *range_values])] if range_values else [value],
        "checks": [
            {"name": "claims_paid_in_priority", "passed": sum(item["recovery"] for item in waterfall) + equity_recovery <= pools + 1e-6, "message": "Waterfall pays prioritised claims before equity"},
            {"name": "no_negative_equity_value", "passed": equity_recovery >= 0, "message": "Equity value floored at zero in distress"},
        ],
        "limitations": [
            "Requires legal claim priority, secured collateral values, intercompany/guarantee claims, administrative costs and going-concern vs liquidation range; outcomes are uncertain and zero-equity case must be shown."
        ],
    }
