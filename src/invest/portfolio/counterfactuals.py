# pylint: disable=line-too-long,too-many-locals,too-many-branches,too-many-statements,too-many-arguments,too-many-return-statements,unused-argument
"""Milestone 7.3.3 — implementable counterfactual comparison with layered wealth and policy selection.

Each alternative independently builds its own implementable transaction plan and is valued from the
reconstructed post-trade portfolio. Wealth is reported in explicit layers and NET wealth is NEVER
substituted with gross wealth:

* ``gross_wealth_multiplier``        — portfolio compounded at expected return, before any costs.
* ``wealth_after_costs``             — after KNOWN transaction costs (costs always applied).
* ``wealth_after_known_taxes``       — after known transaction costs and KNOWN taxes.
* ``conditional_net_wealth_low/high``— defensible bounds when some tax is unknown (tax ∈ [known, upper]).
* ``unknown_tax_exposure_base``      — the base amount whose tax is unknown (drives the range).
* ``recommendation_eligible``        — False when unknown tax is material and no bound can be defended.

Expected return is reported on *covered* capital with the unresolved NAV fraction exposed; an
unconditional full-portfolio expected return is withheld when material exposure is missing. The
recommendation policy is explicit and configurable, evaluated over ALL feasible alternatives on net
wealth, downside, risk, liquidity, concentration and turnover — never forcing an active trade.
"""

from __future__ import annotations

import math

from .expected_returns import RETURN_BASIS_GROUPS, canonical_return_basis

BASELINE_ANNUAL_VOL = 0.15
MIN_VOL = 0.05
MAX_VOL = 0.60
HORIZON_YEARS = 5
INFLATION = 0.02

# WP13 alternatives (Milestone 7.4).  Legacy ``wait``/``high_confidence`` are retained
# for backward compatibility; the eight required alternatives come first in spirit:
# do_nothing, apply, lower_turnover, cash_only, contributions_only,
# risk_reduction_only, strategic_adjustment, deferred_pending_research.
ALTERNATIVES = (
    "do_nothing",
    "apply",
    "lower_turnover",
    "cash_only",
    "contributions_only",
    "risk_reduction_only",
    "strategic_adjustment",
    "deferred_pending_research",
    "wait",
    "high_confidence",
)
NO_ACTION_ALTERNATIVES = frozenset({"do_nothing", "wait", "deferred_pending_research"})

# Explicit, documented, configurable decision policy (replaces ad-hoc 2% / 0.5% thresholds).
DEFAULT_POLICY = {
    # NET-wealth improvement (fraction of NAV over the horizon) required before trading is worthwhile,
    # expressed as a function of the estimate's uncertainty: min + k * annualised uncertainty of the
    # portfolio expected return. Costs are already deducted from net wealth, so this is a margin above
    # cost that reflects estimation error, not a second cost charge.
    "min_improvement_base": 0.005,
    "min_improvement_per_uncertainty": 0.5,
    # Reject a candidate whose downside net wealth is materially worse than no-action.
    "max_downside_deterioration": 0.10,
    # Reject if concentration (HHI) rises above this when the candidate is not clearly better.
    "max_hhi_increase": 0.05,
    # A materially-unknown-tax candidate is not eligible for an unconditional recommendation.
    "unknown_tax_materiality": 0.002,
    # Preference ordering among near-tied candidates: prefer lower turnover.
    "turnover_tiebreak": 0.01,
    # WP7: weights above this are material for return-basis compatibility (mirrors the
    # existing 1e-6 materiality used for unresolved exposure).
    "basis_materiality": 1e-6,
    # Withhold authoritative active recommendations when material weights mix
    # incompatible canonical return bases (total vs price-only vs generic/strategic).
    "withhold_on_incompatible_bases": True,
    # A do-nothing outcome may only be described as economically preferable (optimal)
    # when at least this fraction of weighted expected return is company-specific.
    "min_company_specific_weight_for_optimality_claim": 0.5,
}


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _scenario(name: str, **payload) -> dict:
    return {"name": name, **payload}


def _classify_return(row: dict | None) -> tuple[float | None, str]:
    """Legacy (rate, class) classification kept for backward compatibility.

    The canonical WP7 basis is available via :func:`_canonical_classify` and the
    ``canonical_return_basis`` classifier in expected_returns; moments expose both
    the legacy class weights and the canonical provenance so existing consumers
    keep working while new consumers use the canonical vocabulary.
    """
    if not row:
        return None, "missing"
    if row.get("basis") == "cash":
        return 0.0, "cash"
    rate = _num(row.get("expected_return"))
    if rate is None:
        return None, "missing"
    if row.get("company_specific"):
        return rate, "company_specific"
    return rate, "baseline"


_PROVENANCE_CATEGORY = {
    "verified_total_return": "company_specific_financial_research",
    "conditional_total_return": "company_specific_financial_research",
    "price_only_return": "company_specific_financial_research",
    "strategic_asset_class_baseline": "asset_class_assumptions",
    "generic_market_baseline": "generic_fallback",
    "cash": "cash_assumptions",
    "missing": "unresolved_exposures",
}


def _canonical_classify(row: dict | None) -> tuple[float | None, str]:
    """(annual rate, canonical basis) — missing rates stay missing, never zero."""
    if not row:
        return None, "missing"
    if row.get("basis") == "cash" or row.get("return_basis") == "cash" or row.get("is_cash"):
        return 0.0, "cash"
    rate = _num(row.get("expected_return"))
    if rate is None:
        return None, "missing"
    return rate, canonical_return_basis(row)


def _legacy_class(canonical: str) -> str:
    if canonical in {"verified_total_return", "conditional_total_return", "price_only_return"}:
        return "company_specific"
    if canonical in {"generic_market_baseline", "strategic_asset_class_baseline"}:
        return "baseline"
    return canonical  # cash / missing


def _return_basis_provenance(weights: dict[str, float], expected_returns: dict[str, dict], canonical_by_asset: dict[str, str]) -> dict:
    """Proportions of weights and covered expected return by return provenance.

    Categories follow WP7: company-specific financial research, asset-class
    assumptions, generic fallback, cash assumptions and unresolved exposures.
    Unresolved exposure contributes no return (its contribution is ``None``, never
    zero); shares of covered expected return are only defined when the covered
    expected return itself is non-trivial.
    """
    total_weight = sum(weights.values())
    covered_expected = 0.0
    category_weight: dict[str, float] = {}
    category_contribution: dict[str, float] = {}
    basis_weight: dict[str, float] = {}
    for asset_id, weight in weights.items():
        canonical = canonical_by_asset.get(asset_id, "missing")
        category = _PROVENANCE_CATEGORY.get(canonical, "unresolved_exposures")
        category_weight[category] = category_weight.get(category, 0.0) + weight
        basis_weight[canonical] = basis_weight.get(canonical, 0.0) + weight
        rate = _num((expected_returns.get(asset_id) or {}).get("expected_return"))
        if canonical == "cash":
            rate = 0.0 if rate is None else rate
        if rate is not None:
            covered_expected += weight * rate
            category_contribution[category] = category_contribution.get(category, 0.0) + weight * rate
    categories = {}
    for category in (
        "company_specific_financial_research",
        "asset_class_assumptions",
        "generic_fallback",
        "cash_assumptions",
        "unresolved_exposures",
    ):
        weight = category_weight.get(category, 0.0)
        contribution = category_contribution.get(category)
        categories[category] = {
            "weight": round(weight, 6),
            "weight_fraction": round(weight / total_weight, 6) if total_weight > 0 else None,
            "expected_return_contribution": (round(contribution, 6) if contribution is not None else None),
            "share_of_covered_expected_return": (
                round(contribution / covered_expected, 6)
                if contribution is not None and abs(covered_expected) > 1e-9
                else None
            ),
        }
    return {
        "basis": "weight_and_expected_return_contribution_by_provenance",
        "total_weight": round(total_weight, 6),
        "categories": categories,
        "company_specific_financial_research_weight_fraction": categories["company_specific_financial_research"]["weight_fraction"],
        "asset_class_assumptions_weight_fraction": categories["asset_class_assumptions"]["weight_fraction"],
        "generic_fallback_weight_fraction": categories["generic_fallback"]["weight_fraction"],
        "cash_assumptions_weight_fraction": categories["cash_assumptions"]["weight_fraction"],
        "unresolved_exposures_weight_fraction": categories["unresolved_exposures"]["weight_fraction"],
        "company_specific_expected_return_share": categories["company_specific_financial_research"]["share_of_covered_expected_return"],
        "asset_class_assumptions_expected_return_share": categories["asset_class_assumptions"]["share_of_covered_expected_return"],
        "generic_fallback_expected_return_share": categories["generic_fallback"]["share_of_covered_expected_return"],
        "cash_expected_return_share": categories["cash_assumptions"]["share_of_covered_expected_return"],
        "by_canonical_basis": {
            basis: {
                "weight": round(weight, 6),
                "weight_fraction": round(weight / total_weight, 6) if total_weight > 0 else None,
            }
            for basis, weight in sorted(basis_weight.items())
        },
        "note": (
            "Generic fallback and asset-class assumptions are labelled provenance, never company-specific research. "
            "Unresolved exposures contribute no expected return (contribution None, never zero)."
        ),
    }


# Public alias: the same structured block under the WP7 expected-return name.
expected_return_provenance = _return_basis_provenance


def _basis_compatibility(canonical_weight: dict[str, float], *, materiality: float = 1e-6) -> dict:
    """Compatibility of material canonical bases in one portfolio's weights.

    Verified/conditional totals share the ``total_return`` group; price-only,
    generic-baseline and strategic-baseline each form their own group.  Cash is
    compatible with everything and missing is absence (already surfaced via
    unresolved weight), so neither blocks compatibility by itself.
    """
    material_bases = [basis for basis, weight in canonical_weight.items() if weight > materiality and basis not in {"missing", "cash"}]
    material_groups = sorted({RETURN_BASIS_GROUPS.get(basis, basis) for basis in material_bases})
    compatible = len(material_groups) <= 1
    reason = None
    if not compatible:
        reason = (
            "material weights mix incompatible return-basis groups "
            f"({', '.join(material_groups)}; canonical bases: {', '.join(sorted(material_bases))}); "
            "price-only, total-return and baseline estimates are not equivalent"
        )
    return {
        "compatible": compatible,
        "materiality": materiality,
        "material_groups": material_groups,
        "material_canonical_bases": sorted(material_bases),
        "canonical_basis_weight": {basis: round(weight, 6) for basis, weight in sorted(canonical_weight.items())},
        "reason": reason,
    }


def _portfolio_moments(weights: dict[str, float], expected_returns: dict[str, dict], *, horizon: int | None = HORIZON_YEARS, covariance: dict | None = None) -> dict:
    """Portfolio expected return on COVERED capital with explicit unresolved exposure.

    Missing expected returns are excluded from the numerator; the unresolved NAV weight is exposed so
    the caller never treats it as a 0% return. ``total_expected_return_available`` is True only when
    covered weight is 1.0 (no material exposure missing); otherwise it is a conditional figure on the
    covered book and ``unresolved_weight`` must be disclosed.
    """
    expected_returns = expected_returns or {}
    covered_expected = 0.0
    covered_downside = 0.0
    covered_weight = 0.0
    missing_weight = 0.0
    by_class = {"company_specific": 0.0, "baseline": 0.0, "cash": 0.0, "missing": 0.0}
    canonical_by_asset: dict[str, str] = {}
    canonical_weight: dict[str, float] = {}
    for asset_id, weight in weights.items():
        rate, canonical = _canonical_classify(expected_returns.get(asset_id))
        canonical_by_asset[asset_id] = canonical
        canonical_weight[canonical] = canonical_weight.get(canonical, 0.0) + weight
        by_class[_legacy_class(canonical)] += weight
        if rate is None:
            missing_weight += weight
            continue
        covered_weight += weight
        covered_expected += weight * rate
        down = _num((expected_returns.get(asset_id) or {}).get("downside"))
        covered_downside += weight * (rate if down is None else down)
    vol = _portfolio_volatility(weights, expected_returns, covariance)
    provenance = _return_basis_provenance(weights, expected_returns, canonical_by_asset)
    compatibility = _basis_compatibility(canonical_weight)
    basis_mix = {basis: round(weight, 6) for basis, weight in sorted(canonical_weight.items())}
    # Expected return on covered capital (does NOT impute a return for the unresolved fraction).
    expected_on_covered = (covered_expected / covered_weight) if covered_weight > 0 else None
    downside_on_covered = (covered_downside / covered_weight) if covered_weight > 0 else None
    unavailable_material = missing_weight > 1e-6
    gross_wealth = (1.0 + covered_expected) ** HORIZON_YEARS if covered_weight > 0 and not unavailable_material else None
    return {
        "expected_annual_return_on_covered": expected_on_covered,
        "downside_annual_return_on_covered": downside_on_covered,
        "covered_weight": covered_weight,
        "unresolved_weight": missing_weight,
        "total_expected_return_available": bool(covered_weight > 0 and not unavailable_material),
        # Portfolio total expected return (all weights covered); None when material exposure is missing.
        "expected_annual_return": ((covered_expected) if not unavailable_material else None),
        "downside_annual_return": (min(covered_downside, covered_expected - 1.28 * vol) if covered_weight > 0 and not unavailable_material else None),
        "volatility": vol,
        "horizon_years": horizon,
        "return_classification_weight": {k: round(v, 6) for k, v in by_class.items()},
        # WP7 basis transparency: canonical mix, compatibility and structured
        # provenance. Numerical moments above are unchanged (alternatives remain
        # visible); compatibility governs whether an active recommendation may be
        # made from them (see _recommend).
        "return_basis_by_asset": canonical_by_asset,
        "return_basis_weight": basis_mix,
        "return_basis_mix": basis_mix,
        "basis_mix": basis_mix,
        "return_bases_compatible": compatibility["compatible"],
        "basis_compatibility": compatibility,
        "return_basis_provenance": provenance,
        "expected_return_provenance": provenance,
        "gross_wealth_multiplier": gross_wealth,
        # ECONOMIC downside wealth from the downside-return scenario (adverse performance, NOT tax).
        "downside_wealth_multiplier": (1.0 + min(covered_downside, covered_expected - 1.28 * vol)) ** HORIZON_YEARS if (covered_weight > 0 and not unavailable_material) else None,
    }


def _security_vol(expected: dict) -> float:
    rate = _num(expected.get("expected_return"))
    downside = _num(expected.get("downside"))
    if rate is None:
        return BASELINE_ANNUAL_VOL
    if downside is not None:
        return max(MIN_VOL, min(MAX_VOL, abs(rate - downside) / 1.28))
    return BASELINE_ANNUAL_VOL


def _portfolio_volatility(weights: dict[str, float], expected_returns: dict[str, dict], covariance: dict | None) -> float:
    order = (covariance or {}).get("asset_order") or []
    matrix = (covariance or {}).get("covariance") or []
    if order and matrix and len(order) == len(matrix):
        idx = {aid: i for i, aid in enumerate(order)}
        var = 0.0
        for a, wa in weights.items():
            if a not in idx:
                continue
            for b, wb in weights.items():
                if b in idx:
                    var += wa * wb * matrix[idx[a]][idx[b]]
        return math.sqrt(max(0.0, var))
    vol_sq = 0.0
    for asset_id, weight in weights.items():
        vol_sq += (weight * _security_vol(expected_returns.get(asset_id) or {})) ** 2
    return math.sqrt(vol_sq)


def _concentration(weights: dict[str, float]) -> dict:
    hhi = sum(value * value for value in weights.values() if value > 0)
    return {"hhi": hhi, "effective_positions": (1.0 / hhi) if hhi > 0 else None, "largest_weight": max(weights.values()) if weights else 0.0}


def _liquidity(weights: dict[str, float], base: dict) -> float:
    total = 0.0
    for asset_id, weight in weights.items():
        holding = (base.get("holdings") or {}).get(asset_id) or {}
        if not holding.get("restricted") and holding.get("investable"):
            total += weight
    return total


def _strategic_targets(base: dict) -> dict | None:
    """Explicit per-security strategic target weights from ``base``, if supplied.

    Recognised carriers: ``strategic_target_weights`` (the documented WP13 input),
    ``strategic_targets``, or a ``strategic_allocation`` dict containing
    ``target_weights``.  No target is manufactured when none is supplied.
    """
    for key in ("strategic_target_weights", "strategic_targets"):
        value = (base or {}).get(key)
        if isinstance(value, dict) and value:
            return value
    allocation = (base or {}).get("strategic_allocation")
    if isinstance(allocation, dict):
        value = allocation.get("target_weights") or allocation.get("strategic_target_weights")
        if isinstance(value, dict) and value:
            return value
    return None


def _contributions_amount(base: dict) -> float | None:
    for key in ("contributions", "contribution_amount", "new_contributions"):
        value = _num((base or {}).get(key))
        if value is not None:
            return value
    return None


def _alternative_availability(mode: str, base: dict) -> tuple[bool, str | None, str]:
    """(available, reason, semantics) for a WP13 alternative.

    Unavailable alternatives are still reported (with current weights and no
    trades) rather than omitted, so the absence is explicit.
    """
    if mode == "contributions_only":
        amount = _contributions_amount(base)
        if amount is None or amount <= 0:
            return (
                False,
                "contributions not provided: no positive contributions amount in base; "
                "contributions_only requires new contributions (cash_only covers deploying existing available cash)",
                "unavailable_no_contributions",
            )
        return True, None, "deploy_contributions_only_never_sell"
    if mode == "strategic_adjustment":
        if _strategic_targets(base) is None:
            return (
                False,
                "strategic target weights absent: base['strategic_target_weights'] not provided; "
                "no strategic target manufactured",
                "unavailable_no_strategic_target",
            )
        return True, None, "explicit_strategic_target_weights"
    if mode == "deferred_pending_research":
        return (
            True,
            "deferred pending completion of company-specific research; current holdings retained without an optimality claim",
            "deferred_pending_research",
        )
    if mode == "risk_reduction_only":
        return True, None, "reduce_negative_downside_exposures_toward_cash_no_purchases"
    if mode == "cash_only":
        cash_available = _num(base.get("cash_weight"))
        if cash_available is None:
            cash_amount = _num(base.get("available_cash"))
            nav = _num(base.get("nav"))
            cash_available = (cash_amount / nav) if cash_amount and nav else None
        if not cash_available or cash_available <= 1e-9:
            return False, "no deployable available cash; cash_only cannot deploy contributions or sell holdings", "unavailable_no_cash"
        return True, None, "deploy_available_cash_no_sales"
    return True, None, mode


def _target_for(mode: str, current: dict[str, float], target: dict[str, float], *, base: dict, cash_weight: float, expected_returns: dict | None = None) -> dict[str, float] | None:
    if mode in {"do_nothing", "wait", "deferred_pending_research"}:
        return dict(current)
    if mode == "apply":
        return dict(target)
    if mode in {"cash_only", "contributions_only"}:
        nav = _num(base.get("nav")) or 0.0
        target_total = sum(float(_num(w) or 0.0) for w in target.values())
        if nav <= 0 or target_total <= 1e-12:
            return dict(current)
        if mode == "contributions_only":
            amount = _contributions_amount(base) or 0.0
            if amount <= 0:
                return dict(current)
            new_nav = nav + amount
            base_weights = {asset_id: weight * nav / new_nav for asset_id, weight in current.items()}
            deploy_fraction = amount / new_nav
        else:
            # Deploy almost all available cash, leaving a small buffer for transaction costs so the
            # resulting orders are funded instead of rejected for a few basis points of cost.
            deploy_fraction = (_num(cash_weight) or 0.0) * 0.98
            if deploy_fraction <= 1e-9:
                return dict(current)
            base_weights = dict(current)
        if sum(base_weights.values()) + deploy_fraction > 1.0 + 1e-6:
            deploy_fraction = max(0.0, 1.0 - sum(base_weights.values()))
        if deploy_fraction <= 1e-9:
            return dict(current)
        deployed = dict(base_weights)
        for asset_id, weight in target.items():
            deployed[asset_id] = deployed.get(asset_id, 0.0) + deploy_fraction * (float(weight) / target_total)
        return deployed
    if mode == "risk_reduction_only":
        # Deterministic: trim 25% of each exposure whose explicit downside return is
        # negative (a measured first de-risking step toward cash, not a liquidation
        # on the downside signal alone); never increase any weight (no purchases),
        # proceeds stay as cash via the trade engine.  Without an explicit negative
        # downside figure no exposure is singled out and the target is current.
        expected = expected_returns if expected_returns is not None else (base.get("expected_returns") or {})
        reduced = {}
        for asset_id, weight in current.items():
            downside = _num((expected.get(asset_id) or {}).get("downside"))
            reduced[asset_id] = 0.75 * weight if (downside is not None and downside < 0) else weight
        return reduced
    if mode == "strategic_adjustment":
        strategic = _strategic_targets(base)
        if strategic is None:
            return dict(current)
        # Complete-vector semantics: the supplied dict is the target over the union
        # universe; assets absent from it are targeted at zero.
        return {asset_id: float(_num(strategic.get(asset_id)) or 0.0) for asset_id in set(current) | set(strategic)}
    if mode == "high_confidence":
        expected = expected_returns if expected_returns is not None else (base.get("expected_returns") or {})
        blended = {}
        for asset_id in set(current) | set(target):
            row = expected.get(asset_id) or {}
            high = bool(row.get("company_specific"))
            blended[asset_id] = target.get(asset_id, 0.0) if high else current.get(asset_id, 0.0)
        return blended
    if mode == "lower_turnover":
        return {asset_id: 0.5 * (current.get(asset_id, 0.0) + target.get(asset_id, 0.0)) for asset_id in set(current) | set(target)}
    raise ValueError(f"unknown alternative: {mode}")


def _reconstruct_post_trade(base: dict, current_weights: dict[str, float], plan: dict, cash_weight: float, *, nav: float) -> tuple[dict[str, float], float, dict]:
    if nav <= 0:
        return dict(current_weights), cash_weight, {"executed_trades": 0}
    contributions = max(0.0, _num((base or {}).get("contributions")) or 0.0)
    effective_nav = nav + contributions
    weights = {asset_id: weight * nav / effective_nav for asset_id, weight in current_weights.items()}
    effective_cash = (cash_weight * nav + contributions) / effective_nav
    spent = 0.0
    raised = 0.0
    executed = 0
    for sell in plan.get("sells") or []:
        asset_id = sell.get("asset_id")
        value = abs(_num(sell.get("value_base")) or 0.0)
        cost = (_num((sell.get("cost") or {}).get("total_base")) if (sell.get("cost") or {}).get("total_base") is not None else (_num((sell.get("cost") or {}).get("total")) or 0.0))
        known_tax = _num(((sell.get("tax") or {}).get("estimate") or {}).get("tax")) or 0.0
        weights[asset_id] = max(0.0, (_num(weights.get(asset_id)) or 0.0) - value / effective_nav)
        raised += value - cost - max(0.0, known_tax)
        executed += 1
    for buy in plan.get("funded_buys") or []:
        asset_id = buy.get("asset_id")
        value = _num(buy.get("value_base")) or 0.0
        cost = (_num((buy.get("cost") or {}).get("total_base")) if (buy.get("cost") or {}).get("total_base") is not None else (_num((buy.get("cost") or {}).get("total")) or 0.0))
        weights[asset_id] = (_num(weights.get(asset_id)) or 0.0) + value / effective_nav
        spent += value + cost
        executed += 1
    cash_new = max(0.0, effective_cash + (raised - spent) / effective_nav)
    return weights, cash_new, {"executed_trades": executed, "spent_base": spent, "raised_base": raised, "effective_nav": effective_nav}


def _plan_costs(plan: dict) -> dict:
    """Transaction cost and tax for a plan, with unknown-tax EXPOSURE quantified.

    ``unknown_tax_base`` is the disposal base amount whose tax could not be established (so a
    defensible upper bound is the full disposal value times a configurable max tax rate, and a lower
    bound is the known tax). ``tax_known`` is False only when at least one sale's tax is estimated but
    unknown; a plan with no sells, or no estimator, has positive-known-tax semantics.
    """
    tx = 0.0
    tax_known_total = 0.0
    unknown_base = 0.0
    tax_estimated = False
    for trade in plan.get("trades") or []:
        cost = trade.get("cost") or {}
        tx += _num(cost.get("total_base")) if cost.get("total_base") is not None else (_num(cost.get("total")) or 0.0)
    for sell in plan.get("sells") or []:
        tax_block = sell.get("tax") or {}
        if not tax_block:
            continue
        tax_estimated = True
        estimate = tax_block.get("estimate") or {}
        value = _num(estimate.get("tax"))
        if value is None:
            unknown_base += abs(_num(sell.get("value_base")) or 0.0)
        else:
            tax_known_total += value
    return {
        "transaction_cost_base": tx,
        "known_tax_base": tax_known_total,
        "unknown_tax_base": unknown_base,
        "tax_estimated": tax_estimated,
        "tax_known": unknown_base <= 1e-9,
    }


def _wealth_layers(*, gross: float | None, costs: dict, nav: float, policy: dict, downside_gross: float | None = None) -> dict:
    """Construct the explicit wealth layers from a gross multiplier and plan costs.

    Economic downside wealth (from the adverse downside-return scenario) is a SEPARATE layer from the
    tax-uncertainty bounds, and has costs/known-taxes deducted consistently.
    """
    if gross is None or nav <= 0:
        return {
            "wealth_after_costs": None,
            "wealth_after_known_taxes": None,
            "conditional_net_wealth_low": None,
            "conditional_net_wealth_high": None,
            "downside_wealth_after_known_taxes": None,
            "unknown_tax_exposure_base": costs.get("unknown_tax_base"),
            "unknown_tax_fraction_base": (costs.get("unknown_tax_base", 0.0) / nav) if nav > 0 else None,
            "recommendation_eligible": False,
            "tax_uncertainty_material": False,
        }
    tx_fraction = costs["transaction_cost_base"] / nav
    known_tax_fraction = costs["known_tax_base"] / nav
    unknown_fraction = costs["unknown_tax_base"] / nav
    after_costs = (1.0 - tx_fraction) * gross
    after_known_taxes = (1.0 - tx_fraction - known_tax_fraction) * gross
    # Defensible bounds for the ADDITIONAL tax on the unknown exposure, in wealth terms:
    #   * LOW  (conservative / worst case) deducts the MAXIMUM plausible additional tax.
    #   * HIGH (optimistic / best case)    deducts the MINIMUM additional tax (zero here).
    # Known transaction costs and known taxes are deducted in BOTH endpoints. The additional tax is a
    # one-off cost reducing the capital base, so its wealth impact is the cost fraction times the gross
    # multiplier. Therefore low <= high always, and increasing the potential tax lowers the low bound.
    max_tax_rate = float(policy.get("unknown_tax_max_rate", 0.42))
    unknown_max_fraction = unknown_fraction * max_tax_rate
    conditional_low = (1.0 - tx_fraction - known_tax_fraction - unknown_max_fraction) * gross
    conditional_high = after_known_taxes
    # Guard the invariant defensively (a negative tax rate could invert the ordering).
    conditional_low, conditional_high = min(conditional_low, conditional_high), max(conditional_low, conditional_high)
    tax_uncertainty_material = unknown_fraction >= float(policy.get("unknown_tax_materiality", 0.002))
    # A plan with material unknown tax is NOT eligible for an unconditional recommendation until the
    # tax is established (manual review) — we never assume zero tax.
    eligible = not tax_uncertainty_material
    # Economic downside wealth: adverse performance, same cost/tax deductions (known only; unknown tax
    # excluded here because it is a separate uncertainty axis).
    cost_fraction_known = tx_fraction + known_tax_fraction
    downside_wealth = None
    if downside_gross is not None:
        downside_wealth = (1.0 - cost_fraction_known) * downside_gross
    return {
        "wealth_after_costs": after_costs,
        "wealth_after_known_taxes": after_known_taxes,
        "conditional_net_wealth_low": conditional_low,
        "conditional_net_wealth_high": conditional_high,
        "downside_wealth_after_known_taxes": downside_wealth,
        "unknown_tax_exposure_base": costs.get("unknown_tax_base"),
        "unknown_tax_fraction_base": unknown_fraction,
        "tax_uncertainty_material": tax_uncertainty_material,
        "recommendation_eligible": eligible,
    }


def compare_alternatives(
    base: dict,
    *,
    current_weights: dict[str, float],
    target_weights: dict[str, float],
    cash_weight: float,
    expected_returns: dict[str, dict],
    build_plan,
    covariance: dict | None = None,
    constraints: dict | None = None,
    nav: float | None = None,
    apply_tax=None,
    policy: dict | None = None,
) -> dict:
    """Compare alternatives from their own implementable plans; select via an explicit policy."""
    from .optimizer_constraints import evaluate_constraints  # pylint: disable=import-outside-toplevel

    constraints = constraints or {}
    merged_policy = {**DEFAULT_POLICY, **(policy or {})}
    nav = _num(nav) if nav is not None else (_num(base.get("nav")) or 0.0)
    scenarios = {}
    for mode in ALTERNATIVES:
        available, availability_reason, semantics = _alternative_availability(mode, base)
        target = _target_for(mode, current_weights, target_weights, base=base, cash_weight=cash_weight, expected_returns=expected_returns)
        if mode == "deferred_pending_research":
            alternative_status = "deferred_pending_research"
        elif not available:
            alternative_status = "unavailable"
        elif mode in NO_ACTION_ALTERNATIVES:
            alternative_status = "no_action"
        else:
            alternative_status = "available"
        if not available or mode in NO_ACTION_ALTERNATIVES or (target == current_weights and mode not in {"cash_only", "contributions_only"}):
            plan = {"trades": [], "sells": [], "funded_buys": [], "unfunded_buys": [], "cash": {}, "status": "no_action" if available else "unavailable"}
        else:
            plan = build_plan(target) if build_plan else {"trades": [], "sells": [], "funded_buys": [], "unfunded_buys": [], "cash": {}}
            if apply_tax:
                plan = apply_tax(plan)
        post_weights, post_cash, exec_detail = _reconstruct_post_trade(base, current_weights, plan, cash_weight, nav=nav)
        costs = _plan_costs(plan)
        moments = _portfolio_moments(post_weights, expected_returns, covariance=covariance)
        layers = _wealth_layers(gross=moments["gross_wealth_multiplier"], costs=costs, nav=nav, policy=merged_policy, downside_gross=moments.get("downside_wealth_multiplier"))
        evaluation = None
        if constraints:
            evaluation = evaluate_constraints(
                post_weights, constraints={**constraints, "max_turnover": None}, current_weights=current_weights, metadata=base.get("metadata") or {}, cash_weight=post_cash
            )
            allowed = constraints.get("max_turnover")
            turnover = _turnover(post_weights, current_weights)
            if allowed is not None and mode not in NO_ACTION_ALTERNATIVES and turnover > float(allowed) + 1e-9:
                evaluation["feasible"] = False
                evaluation.setdefault("binding_constraints", []).append("max_turnover")
        scenarios[mode] = _scenario(
            mode,
            available=available,
            availability_reason=availability_reason,
            alternative_status=alternative_status,
            alternative_semantics=semantics,
            deferred_pending_research=(mode == "deferred_pending_research"),
            target_weights=dict(target),
            weights=post_weights,
            cash_weight=post_cash,
            **moments,
            **layers,
            expected_cost_fraction_base=(costs["transaction_cost_base"] / nav) if nav > 0 else None,
            estimated_cost_base=costs["transaction_cost_base"],
            estimated_known_tax_base=costs["known_tax_base"],
            estimated_tax_base=costs["known_tax_base"],
            tax_estimated=costs["tax_estimated"],
            tax_known=costs["tax_known"],
            turnover=_turnover(post_weights, current_weights),
            executed_trades=exec_detail.get("executed_trades", 0),
            unfunded_buys=len(plan.get("unfunded_buys") or []),
            concentration=_concentration(post_weights),
            liquidity=_liquidity(post_weights, base),
            feasibility=(evaluation or {}).get("feasible", True),
            constraints=evaluation,
        )
    recommendation = _recommend(scenarios, policy=merged_policy, nav=nav)
    current_provenance = (scenarios.get("do_nothing") or {}).get("return_basis_provenance")
    return {
        "alternatives": scenarios,
        "alternatives_considered": list(ALTERNATIVES),
        "expected_return_provenance": current_provenance,
        "return_basis_provenance": current_provenance,
        "recommendation": recommendation,
        "policy": merged_policy,
        "cost_model": "layered_gross_after_costs_after_known_taxes_conditional_bounds",
        "covariance_basis": "shared_covariance_matrix" if (covariance and covariance.get("covariance")) else "diagonal_security_vol_fallback",
        "inflation": INFLATION,
        "note": (
            "Wealth is layered (gross, after costs, after known taxes) with conditional bounds and quantified unknown-tax "
            "exposure; gross is never substituted for net. Expected return is on covered capital with unresolved exposure "
            "disclosed. Canonical return-basis mix, compatibility and provenance are reported per alternative; material "
            "incompatible basis mixes withhold the active recommendation while all numerical alternatives remain visible. "
            "Selection uses an explicit policy over all feasible alternatives; no active trade is forced."
        ),
    }


def _turnover(a: dict[str, float], b: dict[str, float]) -> float:
    keys = set(a) | set(b)
    return sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in keys) / 2.0


def _selection_wealth(scenario: dict) -> float | None:
    """Wealth used for selection: after-known-taxes when eligible; low bound otherwise (never gross)."""
    if not scenario.get("recommendation_eligible", True):
        # Material unknown tax: use the conservative low bound for selection (and flag ineligibility).
        return scenario.get("conditional_net_wealth_low")
    return scenario.get("wealth_after_known_taxes")


def _company_specific_fraction(scenario: dict) -> float | None:
    """Company-specific weight fraction from a scenario provenance block, if present."""
    provenance = scenario.get("return_basis_provenance") or scenario.get("expected_return_provenance")
    if not isinstance(provenance, dict):
        return None
    flat = _num(provenance.get("company_specific_financial_research_weight_fraction"))
    if flat is not None:
        return flat
    categories = provenance.get("categories") or {}
    bucket = categories.get("company_specific_financial_research") or {}
    return _num(bucket.get("weight_fraction"))


def _recommend(scenarios: dict, *, policy: dict, nav: float) -> dict:
    """Evaluate ALL feasible alternatives together on net wealth + risk + policy; never force a trade.

    WP7/WP13 semantics: scenarios carrying an explicit canonical basis-compatibility
    verdict of False withhold any authoritative active recommendation (the numerical
    alternatives remain visible); legacy scenario dicts without basis fields are
    treated as compatible for backward compatibility.  Every do-nothing outcome
    carries a ``reason_code`` distinguishing why no action is selected.
    """
    policy = policy or {}

    def _pol(key, default):
        value = policy.get(key, default)
        return default if value is None else value

    base_scenario = scenarios.get("do_nothing") or {}
    base_wealth = _selection_wealth(base_scenario)
    base_gross = base_scenario.get("gross_wealth_multiplier")
    do_nothing_feasible = bool(base_scenario.get("feasibility", True))
    any_feasible = any(bool(sc.get("feasibility", True)) for sc in scenarios.values())
    base_compatible = base_scenario.get("return_bases_compatible")
    withhold_on_bases = bool(_pol("withhold_on_incompatible_bases", True))
    min_company = float(_pol("min_company_specific_weight_for_optimality_claim", 0.5))
    base_company_fraction = _company_specific_fraction(base_scenario)
    insufficient_research = base_company_fraction is not None and base_company_fraction < min_company
    rows = {}
    for mode, scenario in scenarios.items():
        wealth = _selection_wealth(scenario)
        vol = scenario.get("volatility")
        unresolved = scenario.get("unresolved_weight") or 0.0
        # Annualised uncertainty proxy for the improvement margin: expected-return uncertainty via vol
        # scaled by the horizon (1-sigma wealth) is too coarse; use the vol contribution to the delta.
        improvement_margin = float(_pol("min_improvement_base", DEFAULT_POLICY["min_improvement_base"])) + float(
            _pol("min_improvement_per_uncertainty", DEFAULT_POLICY["min_improvement_per_uncertainty"])
        ) * (vol or 0.0) * math.sqrt(HORIZON_YEARS) * 0.1
        eligible = bool(scenario.get("recommendation_eligible", True))
        implemented = (scenario.get("executed_trades") or 0) > 0
        delta = (wealth - base_wealth) if (wealth is not None and base_wealth is not None) else None
        gross = scenario.get("gross_wealth_multiplier")
        gross_delta = (gross - base_gross) if (gross is not None and base_gross is not None) else None
        rows[mode] = {
            "feasible": bool(scenario.get("feasibility", True)),
            "available": bool(scenario.get("available", True)),
            "availability_reason": scenario.get("availability_reason"),
            "alternative_status": scenario.get("alternative_status"),
            "recommendation_eligible": eligible,
            "implemented": implemented,
            "selection_wealth": wealth,
            "delta_vs_no_action": delta,
            "gross_delta_vs_no_action": gross_delta,
            "required_improvement": improvement_margin,
            "downside": scenario.get("downside_annual_return"),
            "economic_downside_wealth": scenario.get("downside_wealth_after_known_taxes"),
            "volatility": vol,
            "hhi": (scenario.get("concentration") or {}).get("hhi"),
            "liquidity": scenario.get("liquidity"),
            "turnover": scenario.get("turnover"),
            "unresolved_weight": unresolved,
            "return_bases_compatible": scenario.get("return_bases_compatible"),
            "return_basis_mix": scenario.get("return_basis_mix") or scenario.get("return_basis_weight"),
            "company_specific_weight_fraction": _company_specific_fraction(scenario),
        }
    base_hhi = (rows.get("do_nothing") or {}).get("hhi") or 0.0
    base_downside = base_scenario.get("downside_wealth_after_known_taxes")
    qualified = []
    rejections = {}
    for mode, row in rows.items():
        if mode in NO_ACTION_ALTERNATIVES:
            if mode == "deferred_pending_research":
                rejections[mode] = "deferred pending research: no trades by design until company-specific research completes"
            continue
        if not row["available"]:
            rejections[mode] = f"unavailable: {row['availability_reason'] or 'alternative unavailable'}"
            continue
        if not row["feasible"]:
            rejections[mode] = "infeasible (hard constraint)"
            continue
        if insufficient_research:
            rejections[mode] = (
                "withheld: company-specific research covers only "
                f"{base_company_fraction:.1%} of weighted expected return "
                f"(minimum {min_company:.0%}); active trades on unresolved/generic estimates need explicit user review"
            )
            continue
        if withhold_on_bases and base_compatible is False:
            compat_reason = ((base_scenario.get("basis_compatibility") or {}).get("reason")) or "current portfolio mixes incompatible return bases"
            rejections[mode] = f"withheld: incompatible return bases ({compat_reason})"
            continue
        if withhold_on_bases and row["return_bases_compatible"] is False:
            compat_reason = ((scenarios[mode].get("basis_compatibility") or {}).get("reason")) or "candidate mixes incompatible return bases"
            rejections[mode] = f"incompatible return bases: {compat_reason}"
            continue
        if not row["implemented"]:
            rejections[mode] = "no executable transactions"
            continue
        if not row["recommendation_eligible"]:
            rejections[mode] = "requires manual review: material unknown tax"
            continue
        if row["selection_wealth"] is None or base_wealth is None:
            rejections[mode] = "net wealth unavailable (missing expected return on material exposure)"
            continue
        if row["delta_vs_no_action"] is None or row["delta_vs_no_action"] <= row["required_improvement"]:
            rejections[mode] = f"improvement {row['delta_vs_no_action']:+.4f} below required margin {row['required_improvement']:.4f}"
            continue
        # Economic downside risk: reject if the candidate's ECONOMIC downside wealth (adverse scenario)
        # is materially worse than no-action. This is distinct from tax uncertainty.
        cand_down = scenarios[mode].get("downside_wealth_after_known_taxes")
        if base_downside is not None and cand_down is not None and (base_downside - cand_down) > float(_pol("max_downside_deterioration", DEFAULT_POLICY["max_downside_deterioration"])):
            rejections[mode] = "downside materially worse than no-action"
            continue
        if row["hhi"] is not None and (row["hhi"] - base_hhi) > float(_pol("max_hhi_increase", DEFAULT_POLICY["max_hhi_increase"])) and row["delta_vs_no_action"] < 2 * row["required_improvement"]:
            rejections[mode] = "concentration increases without proportionate benefit"
            continue
        qualified.append((mode, row["delta_vs_no_action"], row["turnover"] or 0.0))
    reasons = {mode: {**row, "selected": False} for mode, row in rows.items()}
    if not qualified:
        # No active candidate qualifies. Distinguish a genuinely infeasible mandate (no feasible
        # portfolio at all — including the current holdings violating hard constraints) from a feasible
        # decision to retain the current portfolio. Cash-only is evaluated in the SAME pool above.
        # Status strings feasible_do_nothing/infeasible are preserved for backward compatibility;
        # reason_code carries the WP13 do-nothing semantics.
        if not any_feasible:
            return {
                "selection": "do_nothing",
                "status": "infeasible",
                "reason_code": "infeasible_mandate",
                "reason": "mandate is infeasible: no feasible portfolio satisfies the hard constraints.",
                "candidates": reasons,
                "rejections": rejections,
            }
        if insufficient_research:
            compat_reason = ((base_scenario.get("basis_compatibility") or {}).get("reason")) if base_compatible is False else None
            reason_text = (
                "active recommendation withheld: company-specific financial research covers only "
                f"{base_company_fraction:.1%} of weighted expected return (minimum {min_company:.0%}); retaining "
                "current holdings is NOT a proven-optimal portfolio and active trades on generic/unresolved "
                "estimates require explicit user review"
            )
            if not do_nothing_feasible:
                reason_text += ". Current holdings also violate at least one hard constraint; feasible rebalancing solutions exist but cannot be recommended without sufficient company-specific research, so the violations require analyst review"
            if compat_reason:
                reason_text += f". Additionally, material weights mix incompatible expected-return bases ({compat_reason}); no distributions are fabricated to force compatibility"
            return {
                "selection": "do_nothing",
                "status": "withheld_insufficient_research",
                "reason_code": "insufficient_company_specific_research",
                "reason": reason_text,
                "candidates": reasons,
                "rejections": rejections,
            }
        if withhold_on_bases and base_compatible is False:
            compat_reason = ((base_scenario.get("basis_compatibility") or {}).get("reason")) or "material weights mix incompatible return bases"
            return {
                "selection": "do_nothing",
                "status": "withheld_incompatible_return_bases",
                "reason_code": "incompatible_return_bases",
                "reason": (
                    "active recommendation withheld: material weights mix incompatible expected-return bases "
                    f"({compat_reason}); numerical alternatives are shown unchanged and no distributions are "
                    "fabricated to force compatibility."
                ),
                "candidates": reasons,
                "rejections": rejections,
            }
        active_modes = [mode for mode in rows if mode not in NO_ACTION_ALTERNATIVES]
        company_fraction = base_company_fraction
        implemented_rows = [
            rows[mode]
            for mode in active_modes
            if rows[mode]["available"] and rows[mode]["feasible"] and rows[mode]["implemented"] and rows[mode]["recommendation_eligible"]
        ]
        best_net_delta = max((row["delta_vs_no_action"] for row in implemented_rows if row["delta_vs_no_action"] is not None), default=None)
        best_gross_delta = None
        if best_net_delta is not None:
            best_gross_delta = max(
                (row["gross_delta_vs_no_action"] for row in implemented_rows if row["gross_delta_vs_no_action"] is not None),
                default=None,
            )
        all_active_infeasible = bool(active_modes) and all(not rows[mode]["feasible"] for mode in active_modes if rows[mode].get("available", True))
        any_unknown_tax = any("material unknown tax" in text for text in rejections.values())
        if company_fraction is not None and company_fraction < min_company:
            reason_code = "insufficient_company_specific_research"
            reason = (
                "no feasible, eligible, implementable alternative improves NET wealth beyond the policy margin and risk "
                f"limits; company-specific research covers only {company_fraction:.1%} of weighted expected return, so "
                "retaining current holdings is NOT a proven-optimal portfolio (see deferred_pending_research)."
            )
        elif all_active_infeasible:
            reason_code = "restrictions_prevent_improvements"
            reason = (
                "no feasible, eligible, implementable alternative improves NET wealth beyond the policy margin and risk "
                "limits; hard restrictions prevent every active improvement while the current portfolio remains feasible."
            )
        elif best_net_delta is not None and best_net_delta <= 0 and best_gross_delta is not None and best_gross_delta > 0:
            reason_code = "costs_exceed_expected_benefits"
            reason = (
                "no feasible, eligible, implementable alternative improves NET wealth beyond the policy margin and risk "
                "limits; transaction costs and known taxes exceed the expected gross benefits."
            )
        elif best_net_delta is not None and best_net_delta > 0:
            reason_code = "improvements_economically_insignificant"
            reason = (
                "no feasible, eligible, implementable alternative improves NET wealth beyond the policy margin and risk "
                "limits; remaining improvements are economically insignificant relative to estimation uncertainty."
            )
        elif any_unknown_tax:
            reason_code = "material_unknown_tax_requires_review"
            reason = (
                "no feasible, eligible, implementable alternative improves NET wealth beyond the policy margin and risk "
                "limits; material unknown tax requires manual review before any active recommendation."
            )
        else:
            reason_code = "current_portfolio_preferable"
            reason = (
                "no feasible, eligible, implementable alternative improves NET wealth beyond the policy margin and risk "
                "limits; the current portfolio is preferable on net wealth and risk."
            )
        return {
            "selection": "do_nothing",
            "status": "feasible_do_nothing",
            "reason_code": reason_code,
            "reason": reason,
            "candidates": reasons,
            "rejections": rejections,
        }
    # Rank: highest delta; prefer lower turnover on near ties.
    qualified.sort(key=lambda row: (round(row[1], 6), -row[2]), reverse=True)
    best_mode, best_delta, _ = qualified[0]
    reasons[best_mode]["selected"] = True
    return {
        "selection": best_mode,
        "status": "recommended",
        "reason_code": "active_improvement_selected",
        "reason": f"{best_mode} yields the largest eligible NET-wealth improvement ({best_delta:+.4f} over {HORIZON_YEARS}y) above the required margin, within risk/concentration policy.",
        "candidates": reasons,
        "rejections": rejections,
    }


__all__ = [
    "ALTERNATIVES",
    "BASELINE_ANNUAL_VOL",
    "DEFAULT_POLICY",
    "HORIZON_YEARS",
    "_portfolio_moments",
    "compare_alternatives",
    "expected_return_provenance",
]


def _infeasible_result(reason: str, candidates: dict | None = None) -> dict:
    """Explicit infeasible status (distinct from a feasible do-nothing recommendation)."""
    return {
        "selection": "do_nothing",
        "status": "infeasible",
        "reason_code": "infeasible_mandate",
        "reason": reason,
        "candidates": candidates or {},
        "rejections": {},
    }
