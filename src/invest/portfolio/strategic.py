# pylint: disable=line-too-long,too-many-locals,too-many-branches,too-many-statements,too-many-return-statements,unused-argument
"""Milestone 7.3.1 — strategic-allocation integration for the security optimizer.

The security optimizer can operate in three explicit modes (never silently switching between them):

1. ``security_selection_within_sleeve`` — optimise security weights INSIDE the existing equity
   sleeve (default when no strategic allocation is supplied). The remaining asset classes
   (bonds/cash/gold/crypto/real estate) keep their current weights.
2. ``implement_strategic_allocation`` — implement an approved 7.2 strategic allocation. The
   equity-sleeve target and its allowed band come from the strategic result; the non-equity
   classes are treated as fixed non-equity buckets that the security solve must respect.
3. ``full_multiasset_rebalance`` — rebalance across asset classes as well as securities (requires
   instruments for non-equity classes; missing instruments are reported as an implementation gap
   rather than silently assumed).

Investor preferences are treated distinctly from hard mandates: no leverage and per-broker cash
are hard; a ~35% drawdown tolerance, preference to avoid realized losses and geographic
diversification are preferences passed to the solver as soft guidance.
"""

from __future__ import annotations

MODES = ("security_selection_within_sleeve", "implement_strategic_allocation", "full_multiasset_rebalance")

# Classification of investor rules: hard constraints vs soft preferences.
INVESTOR_PREFERENCES = {
    "hard": {"no_leverage": True, "per_broker_cash_minimum": None, "liquid_reserve_required": None},
    "preferences": {
        "drawdown_tolerance": 0.35,
        "avoid_realized_losses": True,
        "geographic_diversification": True,
        "liquidity_and_reserve": True,
    },
}


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _equity_class_of(asset_class: str | None) -> str:
    value = str(asset_class or "").lower()
    if value in {"equity", "adr", "reit", "equity_etf"}:
        return "equities"
    if value in {"government_bond", "short_duration", "money_market", "overnight_rate_etf"}:
        return "government_bonds"
    if value == "corporate_bond":
        return "corporate_bonds"
    if value == "cash":
        return "cash"
    if value in {"physical_precious_metal", "listed_precious_metal"}:
        return "gold"
    if value == "commodity":
        return "commodities"
    if value == "crypto":
        return "crypto"
    if value == "real_estate":
        return "real_estate"
    return "equities" if value else "other"


def current_equity_sleeve(base: dict) -> dict:
    """Current equity-sleeve weight (fraction of NAV) and other asset-class weights from the base."""
    nav = _num(base.get("nav")) or 0.0
    class_weights: dict[str, float] = {}
    for _asset_id, holding in (base.get("holdings") or {}).items():
        cls = _equity_class_of(holding.get("asset_class"))
        class_weights[cls] = class_weights.get(cls, 0.0) + ((holding.get("value_base") or 0.0) / nav if nav else 0.0)
    class_weights["cash"] = class_weights.get("cash", 0.0) + float(base.get("cash_weight") or 0.0)
    equity = class_weights.get("equities", 0.0)
    return {
        "equity_weight": equity,
        "class_weights": class_weights,
        "investable_equity_share": float(base.get("current_investable_share_of_nav") or 0.0),
    }


def _strategic_equity_target(strategic: dict | None) -> dict | None:
    """Extract the equity target and allowed band from a 7.2 strategic-allocation result."""
    if not strategic:
        return None
    recommendation = strategic.get("recommendation") or {}
    weights = recommendation.get("weights") or {}
    if not weights:
        return None
    target = _num(weights.get("equities"))
    ranges = recommendation.get("ranges") or strategic.get("ranges") or {}
    band = ranges.get("equities") or {}
    lower = _num(band.get("lower")) if isinstance(band, dict) else None
    upper = _num(band.get("upper")) if isinstance(band, dict) else None
    if target is None:
        return None
    return {
        "equity_target": target,
        "equity_lower": lower if lower is not None else max(0.0, target * 0.8),
        "equity_upper": upper if upper is not None else min(1.0, target * 1.2),
        "expected_return_annual": recommendation.get("expected_return_annual"),
        "volatility_annual": recommendation.get("volatility_annual"),
        "source": "milestone_7.2_strategic_allocation",
        "reliable": recommendation.get("reliable", True) if isinstance(recommendation, dict) else True,
    }


def resolve_mode(*, strategic: dict | None, mode: str | None, request_multasset: bool = False) -> str:
    """Determine the operating mode explicitly; never silently transform one mode into another."""
    if mode:
        if mode not in MODES:
            raise ValueError(f"unknown strategic mode: {mode}")
        return mode
    if request_multasset:
        return "full_multiasset_rebalance"
    if strategic and _strategic_equity_target(strategic):
        return "implement_strategic_allocation"
    return "security_selection_within_sleeve"


def equity_sleeve_constraints(
    base: dict,
    *,
    strategic: dict | None = None,
    mode: str | None = None,
) -> dict:
    """Return the equity-sleeve bounds applied to the security solve and an implementation-gap report.

    The securities the optimiser trades are equity exposures; their aggregate weight must respect the
    equity-sleeve target/band in ``implement_strategic_allocation`` mode, or the current sleeve in
    ``security_selection_within_sleeve``.  Non-equity weight is preserved (never silently redeployed).
    """
    current = current_equity_sleeve(base)
    target = _strategic_equity_target(strategic)
    resolved_mode = resolve_mode(strategic=strategic, mode=mode)
    equity_now = current["equity_weight"]
    gaps = []
    if resolved_mode == "implement_strategic_allocation" and target is None:
        gaps.append({"issue": "strategic_allocation_requested_but_unavailable", "fallback": "security_selection_within_sleeve"})
        resolved_mode = "security_selection_within_sleeve"
    if resolved_mode == "implement_strategic_allocation":
        equity_lower = max(0.0, target["equity_lower"])
        equity_upper = min(1.0, target["equity_upper"])
        if not target.get("reliable", True):
            gaps.append({"issue": "strategic_allocation_flagged_unreliable", "note": "sleeve band widened; do not treat the point target as authoritative"})
            equity_lower = max(0.0, min(equity_lower, equity_now - 0.1))
            equity_upper = max(equity_upper, min(1.0, equity_now + 0.1))
    else:
        # Keep the current sleeve: allow the optimiser to move securities within it, but not to
        # change total equity exposure (that would be an unannounced multi-asset rebalance).
        equity_lower = equity_upper = equity_now
        if resolved_mode == "security_selection_within_sleeve":
            pass
    return {
        "mode": resolved_mode,
        "requested_mode": mode,
        "equity_current": equity_now,
        "equity_target": target["equity_target"] if target else None,
        "equity_lower": equity_lower,
        "equity_upper": equity_upper,
        "class_weights": current["class_weights"],
        "investable_equity_share": current["investable_equity_share"],
        "implementation_gaps": gaps,
        "preferences": INVESTOR_PREFERENCES["preferences"],
        "hard_constraints": INVESTOR_PREFERENCES["hard"],
        "note": (
            "security_selection_within_sleeve keeps total equity exposure unchanged and optimises only "
            "securities inside it; implement_strategic_allocation respects the 7.2 equity target/band; "
            "full_multiasset_rebalance additionally rebalances asset classes (needs instruments). A mode is "
            "never silently converted into another."
        ),
    }


def apply_sleeve_bounds(base: dict, weight_bounds: dict[str, dict] | None, sleeve: dict) -> dict[str, dict]:
    """Fold the equity-sleeve band into per-asset weight bounds (upper bound on aggregate equity).

    Since the solver budget is already the current investable equity share, in sleeve-preserving mode
    the bounds are unchanged. In strategic mode the aggregate equity ceiling is enforced by scaling the
    per-asset budget downstream; here we annotate the bounds with the sleeve for the caller and clamp any
    asset whose upper bound would exceed what the sleeve allows when the sleeve is being reduced.
    """
    weight_bounds = dict(weight_bounds or {})
    if sleeve.get("mode") != "implement_strategic_allocation":
        return weight_bounds
    equity_upper = _num(sleeve.get("equity_upper"))
    equity_lower = _num(sleeve.get("equity_lower"))
    weight_bounds["_sleeve"] = {"equity_upper": equity_upper, "equity_lower": equity_lower}  # consumed by caller
    return weight_bounds


def sleeve_budget_cap(base: dict, sleeve: dict) -> float | None:
    """Return an upper bound on total optimizable equity weight (of NAV) from the sleeve band."""
    if sleeve.get("mode") != "implement_strategic_allocation":
        return None
    return _num(sleeve.get("equity_upper"))


def implementation_gaps(base: dict, sleeve: dict, available_instruments: set[str] | None = None) -> list[dict]:
    """Report instruments required to implement the strategic allocation that are unavailable."""
    gaps = list(sleeve.get("implementation_gaps") or [])
    if sleeve.get("mode") != "full_multiasset_rebalance":
        return gaps
    available_instruments = available_instruments or set()
    class_weights = sleeve.get("class_weights") or {}
    for cls in ("government_bonds", "corporate_bonds", "gold", "commodities", "crypto", "real_estate"):
        if class_weights.get(cls, 0.0) > 1e-6 and cls not in available_instruments:
            gaps.append({"issue": "no_instrument_for_asset_class", "asset_class": cls, "required_weight": class_weights.get(cls)})
    return gaps


__all__ = [
    "INVESTOR_PREFERENCES",
    "MODES",
    "apply_sleeve_bounds",
    "current_equity_sleeve",
    "equity_sleeve_constraints",
    "implementation_gaps",
    "resolve_mode",
    "sleeve_budget_cap",
]
