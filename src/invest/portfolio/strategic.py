# pylint: disable=line-too-long,too-many-locals,too-many-branches,too-many-statements,too-many-return-statements,unused-argument,too-many-lines,duplicate-code
"""Milestone 7.3.1 / 7.4 WP10 — strategic-allocation integration for the security optimizer.

The security optimizer can operate in explicit modes (never silently switching between them).
The four WP10 integration semantics are distinct modes:

1. ``security_selection_within_sleeve`` — *current allocation preserved*. Optimise security
   weights INSIDE the existing equity sleeve (default when no strategic allocation is supplied).
   The remaining asset classes (bonds/cash/gold/crypto/real estate) keep their current weights
   and total equity exposure is unchanged.
2. ``strategic_soft_preference`` — *strategic allocation as a soft preference*. The 7.2 target
   and band guide the solve (soft penalty on total equity deviation plus deviation reporting)
   but the hard bounds stay wide: an unreachable soft target is a reported deviation, never an
   infeasible mandate.
3. ``implement_strategic_allocation`` — *strategic allocation as a hard mandate* (existing
   backward-compatible name). The equity-sleeve target and its allowed band come from the
   strategic result; the band is enforced (budget cap for the upper bound, min-total projection
   plus post-solve band check for the lower bound) and unmet targets are reported as
   implementation gaps, never silently relaxed.
4. ``user_specified_target`` — *user-specified target allocation*. Same hard enforcement as (3)
   by default, but the target/band come from the user (``user_target`` argument, or
   ``base["user_specified_target"]`` / ``strategic["user_target"]``), not from the 7.2 engine.
   A user target dict with ``"hard": False`` degrades explicitly to soft guidance while keeping
   the user mode name.

``full_multiasset_rebalance`` (existing) additionally rebalances across asset classes and
requires instruments for non-equity classes; missing instruments are reported as implementation
gaps rather than silently assumed.

Distinctions preserved throughout: whole-portfolio targets (fractions of NAV, the basis of the
7.2 weights) vs the equity-sleeve weight (also a fraction of NAV — the sleeve is *never*
renormalised to the whole portfolio) vs security weights within the sleeve (fractions of NAV
summing to at most the investable share) vs investable capital vs locked/restricted capital
(fixed weight that stays in NAV and is neither redistributed nor spendable).  Trading currency
and economic currency exposure are kept as separate fields wherever the data supplies both.

Investor preferences are treated distinctly from hard mandates: no leverage and per-broker cash
are hard; a long horizon, a ~35% drawdown tolerance, preference to avoid realized losses,
minimum liquidity and geographic diversification are preferences passed to the solver as soft
guidance.
"""

from __future__ import annotations

MODES = (
    "security_selection_within_sleeve",
    "implement_strategic_allocation",
    "full_multiasset_rebalance",
    "strategic_soft_preference",
    "user_specified_target",
)

# The four WP10 semantics (+ the pre-existing multi-asset mode), keyed by mode name.
MODE_SEMANTICS = {
    "security_selection_within_sleeve": "current_allocation_preserved",
    "strategic_soft_preference": "strategic_allocation_soft_preference",
    "implement_strategic_allocation": "strategic_allocation_hard_mandate",
    "user_specified_target": "user_specified_target_allocation",
    "full_multiasset_rebalance": "full_multiasset_rebalance",
}

HARD_MANDATE_MODES = ("implement_strategic_allocation", "user_specified_target")
SOFT_PREFERENCE_MODES = ("strategic_soft_preference",)

# Classification of investor rules: hard constraints vs soft preferences.
INVESTOR_PREFERENCES = {
    "hard": {"no_leverage": True, "long_only": True, "per_broker_cash_minimum": None, "liquid_reserve_required": None},
    "preferences": {
        "long_horizon": True,
        "investment_horizon": "long",
        "drawdown_tolerance": 0.35,
        "avoid_realized_losses": True,
        "geographic_diversification": True,
        "liquidity_and_reserve": True,
        "minimum_liquidity": True,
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
    """Current equity-sleeve weight (fraction of NAV) and other asset-class weights from the base.

    The sleeve weight is a fraction of whole-portfolio NAV; it is never renormalised to 1.
    Locked/restricted (non-investable) capital and the trading-vs-economic currency
    distinction are reported alongside investable capital.
    """
    nav = _num(base.get("nav")) or 0.0
    class_weights: dict[str, float] = {}
    fixed_equity = 0.0
    locked_restricted = 0.0
    currency_distinction = []
    for asset_id, holding in (base.get("holdings") or {}).items():
        cls = _equity_class_of(holding.get("asset_class"))
        weight = (holding.get("value_base") or 0.0) / nav if nav else 0.0
        class_weights[cls] = class_weights.get(cls, 0.0) + weight
        if holding.get("investable") is False:
            reasons = holding.get("reasons") or []
            if holding.get("restricted") or holding.get("locked") or "non_tradable_or_restricted" in reasons:
                locked_restricted += weight
            if cls == "equities":
                fixed_equity += weight
        trading = holding.get("trading_currency") or holding.get("currency")
        economic = holding.get("economic_currency") or holding.get("exposure_currency") or holding.get("currency_exposure")
        if trading and economic and str(trading).upper() != str(economic).upper():
            currency_distinction.append({"asset_id": asset_id, "trading_currency": trading, "economic_currency": economic})
    class_weights["cash"] = class_weights.get("cash", 0.0) + float(base.get("cash_weight") or 0.0)
    equity = class_weights.get("equities", 0.0)
    investable_share = _num(base.get("current_investable_share_of_nav"))
    if investable_share is None:
        investable_value = _num(base.get("investable_value"))
        investable_share = (investable_value / nav) if (investable_value is not None and nav) else 0.0
    return {
        "equity_weight": equity,
        "class_weights": class_weights,
        "whole_portfolio_class_weights": dict(class_weights),
        "equity_sleeve_weight": equity,
        "investable_equity_share": float(investable_share or 0.0),
        "investable_share_of_nav": float(investable_share or 0.0),
        "investable_value": _num(base.get("investable_value")),
        "locked_or_restricted_weight": locked_restricted,
        "locked_restricted_share": locked_restricted,
        "fixed_equity_weight": fixed_equity,
        "deployable_equity_max": float(investable_share or 0.0) + float(base.get("cash_weight") or 0.0),
        "trading_vs_economic_currency": currency_distinction,
    }


def _class_weights_of(container: dict | None) -> dict | None:
    """Extract a whole-portfolio class->weight dict from a strategic/user target container."""
    if not isinstance(container, dict):
        return None
    for key in ("weights", "target_weights", "whole_portfolio_targets", "class_weights"):
        value = container.get(key)
        if isinstance(value, dict) and value:
            return {str(k): float(v) for k, v in value.items() if _num(v) is not None}
    # Bare {class: weight} mapping.
    numeric = {str(k): float(v) for k, v in container.items() if _num(v) is not None and isinstance(k, str)}
    known = {"equities", "government_bonds", "corporate_bonds", "cash", "gold", "commodities", "crypto", "real_estate", "other"}
    bare = {k: v for k, v in numeric.items() if k in known}
    return bare or None


def _band_of(container: dict | None, cls: str) -> tuple[float | None, float | None]:
    if not isinstance(container, dict):
        return None, None
    ranges = container.get("ranges") or {}
    band = ranges.get(cls) if isinstance(ranges, dict) else None
    if isinstance(band, dict):
        return _num(band.get("lower")), _num(band.get("upper"))
    if isinstance(band, (list, tuple)) and len(band) == 2:
        return _num(band[0]), _num(band[1])
    return None, None


def _target_from_weights(weights: dict | None, container: dict | None, *, source: str, reliable=True) -> dict | None:
    if not weights:
        return None
    target = _num(weights.get("equities"))
    if target is None:
        return None
    lower, upper = _band_of(container, "equities")
    # Direct equity_* fields on the container itself (user targets commonly use these).
    if isinstance(container, dict):
        if lower is None:
            lower = _num(container.get("equity_lower")) or _num(container.get("lower"))
        if upper is None:
            upper = _num(container.get("equity_upper")) or _num(container.get("upper"))
        direct = _num(container.get("equity_target"))
        if direct is not None:
            target = direct
    return {
        "equity_target": target,
        "equity_lower": lower if lower is not None else max(0.0, target * 0.8),
        "equity_upper": upper if upper is not None else min(1.0, target * 1.2),
        "class_weights": dict(weights),
        "source": source,
        "reliable": reliable,
    }


def _strategic_equity_target(strategic: dict | None) -> dict | None:
    """Extract the equity target and allowed band from a 7.2 strategic-allocation result."""
    if not strategic:
        return None
    recommendation = strategic.get("recommendation") or {}
    weights = recommendation.get("weights") or {}
    if not weights:
        # Tolerate a bare strategic dict carrying weights/target_weights at the top level.
        weights = _class_weights_of(strategic) or {}
        container = strategic
    else:
        container = recommendation
    if not weights:
        return None
    info = _target_from_weights(weights, container, source="milestone_7.2_strategic_allocation", reliable=recommendation.get("reliable", True) if isinstance(recommendation, dict) else True)
    if info is None:
        return None
    info["expected_return_annual"] = recommendation.get("expected_return_annual") if isinstance(recommendation, dict) else None
    info["volatility_annual"] = recommendation.get("volatility_annual") if isinstance(recommendation, dict) else None
    return info


def _user_target_info(user_target, strategic: dict | None, base: dict | None) -> dict | None:
    """Resolve a user-specified target from the explicit argument, the base, or the strategic dict."""
    candidates = []
    if user_target is not None:
        candidates.append(user_target)
    if base:
        for key in ("user_specified_target", "user_target"):
            if base.get(key) is not None:
                candidates.append(base.get(key))
    if strategic and strategic.get("user_target") is not None:
        candidates.append(strategic.get("user_target"))
    for candidate in candidates:
        if isinstance(candidate, (int, float)):
            target = float(candidate)
            info = {
                "equity_target": target,
                "equity_lower": max(0.0, target * 0.8),
                "equity_upper": min(1.0, target * 1.2),
                "class_weights": {"equities": target},
                "source": "user_specified",
                "reliable": True,
                "hard": True,
            }
            return info
        if not isinstance(candidate, dict):
            continue
        weights = _class_weights_of(candidate)
        info = _target_from_weights(weights, candidate, source="user_specified", reliable=candidate.get("reliable", True))
        if info is None:
            continue
        info["hard"] = bool(candidate.get("hard", True))
        return info
    return None


def _user_target_present(user_target, strategic: dict | None, base: dict | None) -> bool:
    if user_target is not None:
        return True
    if base and (base.get("user_specified_target") is not None or base.get("user_target") is not None):
        return True
    return bool(strategic and strategic.get("user_target") is not None)


def resolve_mode(*, strategic: dict | None, mode: str | None, request_multasset: bool = False, user_target=None, soft_preference: bool = False, base: dict | None = None) -> str:
    """Determine the operating mode explicitly; never silently transform one mode into another."""
    if mode:
        if mode not in MODES:
            raise ValueError(f"unknown strategic mode: {mode}")
        return mode
    if request_multasset:
        return "full_multiasset_rebalance"
    if _user_target_present(user_target, strategic, base):
        return "user_specified_target"
    if soft_preference:
        return "strategic_soft_preference"
    if strategic and _strategic_equity_target(strategic):
        return "implement_strategic_allocation"
    return "security_selection_within_sleeve"


def _available_asset_classes(base: dict, available_instruments) -> set[str]:
    """Asset classes with a permitted instrument in the base (investable holdings), plus cash."""
    available: set[str] = set()
    for holding in (base.get("holdings") or {}).values():
        if holding.get("investable") is False:
            continue
        available.add(_equity_class_of(holding.get("asset_class")))
    if available_instruments:
        for item in available_instruments:
            known = {"equities", "government_bonds", "corporate_bonds", "cash", "gold", "commodities", "crypto", "real_estate"}
            available.add(str(item) if str(item).lower() in known else _equity_class_of(str(item)))
    available.add("cash")
    return available


def equity_sleeve_constraints(
    base: dict,
    *,
    strategic: dict | None = None,
    mode: str | None = None,
    user_target=None,
    soft_preference: bool = False,
    available_instruments: set[str] | None = None,
) -> dict:
    """Return the equity-sleeve bounds applied to the security solve and an implementation-gap report.

    Modes (see module docstring): within-sleeve preserves the current sleeve exactly; the soft
    preference mode leaves hard bounds wide and reports ``soft_equity_target``/band for guidance
    only; the hard mandate and user-target modes enforce their band (``equity_lower``/
    ``equity_upper`` are fractions of whole-portfolio NAV) and report unmet targets as blocking
    implementation gaps without relaxing the band.  Targets are never forced when no permitted
    instrument exists for the asset class.
    """
    current = current_equity_sleeve(base)
    resolved_mode = resolve_mode(strategic=strategic, mode=mode, user_target=user_target, soft_preference=soft_preference, base=base)
    requested_mode = mode
    equity_now = current["equity_weight"]
    gaps: list[dict] = []

    strategic_target = _strategic_equity_target(strategic)
    user_info = _user_target_info(user_target, strategic, base)

    # Primary target by mode.  Within-sleeve keeps the strategic target visible as a reference
    # (backward-compatible equity_target field) without moving the bounds.
    primary = None
    target_source = None
    if resolved_mode == "user_specified_target":
        primary = user_info
        target_source = "user_specified" if user_info else None
    elif resolved_mode in ("implement_strategic_allocation", "strategic_soft_preference", "full_multiasset_rebalance", "security_selection_within_sleeve"):
        primary = strategic_target
        target_source = "milestone_7.2_strategic_allocation" if strategic_target else None

    # Explicit fallbacks when a requested mandate has no target (never silently switch mode:
    # the fallback is recorded as a gap and requested_mode is preserved).
    if resolved_mode == "implement_strategic_allocation" and primary is None:
        gaps.append({"issue": "strategic_allocation_requested_but_unavailable", "fallback": "security_selection_within_sleeve", "blocking": False})
        resolved_mode = "security_selection_within_sleeve"
        primary = None
    if resolved_mode == "user_specified_target" and primary is None:
        gaps.append({"issue": "user_target_requested_but_unavailable", "fallback": "security_selection_within_sleeve", "blocking": False})
        resolved_mode = "security_selection_within_sleeve"
    if resolved_mode == "strategic_soft_preference" and primary is None:
        gaps.append({"issue": "strategic_soft_preference_requested_but_unavailable", "fallback": "security_selection_within_sleeve", "blocking": False})
        resolved_mode = "security_selection_within_sleeve"

    user_hard = True
    if resolved_mode == "user_specified_target" and primary is not None:
        user_hard = bool(primary.get("hard", True))

    is_soft = resolved_mode == "strategic_soft_preference" or (resolved_mode == "user_specified_target" and not user_hard)
    is_hard = resolved_mode == "implement_strategic_allocation" or (resolved_mode == "user_specified_target" and user_hard)

    band_lower = band_upper = None
    if primary is not None:
        band_lower = max(0.0, float(primary["equity_lower"]))
        band_upper = min(1.0, float(primary["equity_upper"]))

    if is_hard and primary is not None and not primary.get("reliable", True):
        gaps.append({"issue": "strategic_allocation_flagged_unreliable", "note": "sleeve band widened; do not treat the point target as authoritative", "blocking": False})
        band_lower = max(0.0, min(band_lower, equity_now - 0.1))
        band_upper = max(band_upper, min(1.0, equity_now + 0.1))

    if is_soft:
        # Soft guidance only: hard bounds stay at the feasible extremes. The band is carried in
        # the soft_* fields and must not make the mandate infeasible.
        equity_lower, equity_upper = 0.0, 1.0
    elif is_hard:
        equity_lower, equity_upper = band_lower, band_upper
    else:
        # Current allocation preserved (within-sleeve and full multi-asset sleeve accounting):
        # allow the optimiser to move securities within it, but not to change total equity
        # exposure (that would be an unannounced multi-asset rebalance).
        equity_lower = equity_upper = equity_now

    whole_targets = None
    if primary is not None and primary.get("class_weights"):
        whole_targets = dict(primary["class_weights"])
    elif resolved_mode == "full_multiasset_rebalance" and strategic_target is not None:
        whole_targets = dict(strategic_target.get("class_weights") or {})

    # Unmet-target / infeasibility reporting for hard mandates; soft deviations are non-blocking.
    mandate_status = "current_preserved"
    if resolved_mode == "full_multiasset_rebalance":
        mandate_status = "multiasset_rebalance"
    elif is_soft:
        mandate_status = "soft_preference"
    elif is_hard:
        mandate_status = "feasible"

    available_classes = _available_asset_classes(base, available_instruments)
    blocking_gap = False
    if primary is not None and (is_hard or is_soft):
        blocking = bool(is_hard)
        target_value = float(primary["equity_target"])
        # No permitted equity instrument to buy into.
        if "equities" not in available_classes and band_lower is not None and band_lower > current["fixed_equity_weight"] + 1e-9:
            gaps.append(
                {
                    "issue": "no_permitted_instrument_for_asset_class",
                    "asset_class": "equities",
                    "target": target_value,
                    "current": equity_now,
                    "blocking": blocking,
                    "note": "no investable equity instrument exists; the target is not forced",
                }
            )
            blocking_gap = blocking_gap or blocking
        # Lower band above everything deployable (investable capital + cash; locked/restricted
        # capital is never counted as deployable).
        if band_lower is not None and band_lower > current["deployable_equity_max"] + 1e-9:
            gaps.append(
                {
                    "issue": "strategic_target_exceeds_deployable_capital",
                    "asset_class": "equities",
                    "target": target_value,
                    "lower": band_lower,
                    "deployable_equity_max": current["deployable_equity_max"],
                    "blocking": blocking,
                    "note": "lower band cannot be reached from investable capital plus cash; locked/restricted capital is not deployable",
                }
            )
            blocking_gap = blocking_gap or blocking
        # Whole-portfolio class targets with no permitted instrument.
        class_now = current["class_weights"]
        for cls, target_w in (whole_targets or {}).items():
            if cls == "equities":
                continue
            if float(target_w) > float(class_now.get(cls, 0.0)) + 1e-9 and cls not in available_classes:
                gaps.append(
                    {"issue": "unmet_asset_class_target_no_permitted_instrument", "asset_class": cls, "target": float(target_w), "current": float(class_now.get(cls, 0.0)), "blocking": blocking}
                )
                blocking_gap = blocking_gap or blocking
    if is_hard and blocking_gap:
        mandate_status = "infeasible"

    soft_dict = None
    if is_soft and primary is not None:
        soft_dict = {
            "target": float(primary["equity_target"]),
            "lower": band_lower,
            "upper": band_upper,
            "guidance": "prefer total equity near the target/inside the band; deviation is reported, not infeasible",
        }

    return {
        "mode": resolved_mode,
        "requested_mode": requested_mode,
        "semantic": MODE_SEMANTICS.get(resolved_mode),
        "integration_semantic": MODE_SEMANTICS.get(resolved_mode),
        "hard_mandate": bool(is_hard),
        "is_soft_preference": bool(is_soft),
        "equity_current": equity_now,
        "equity_target": float(primary["equity_target"]) if primary else None,
        "equity_lower": equity_lower,
        "equity_upper": equity_upper,
        "strategic_equity_target": (float(strategic_target["equity_target"]) if strategic_target else None),
        "strategic_equity_lower": float(strategic_target["equity_lower"]) if strategic_target else None,
        "strategic_equity_upper": float(strategic_target["equity_upper"]) if strategic_target else None,
        "user_equity_target": float(primary["equity_target"]) if (primary and resolved_mode == "user_specified_target") else None,
        "user_equity_lower": band_lower if (primary and resolved_mode == "user_specified_target") else None,
        "user_equity_upper": band_upper if (primary and resolved_mode == "user_specified_target") else None,
        "soft_equity_target": float(primary["equity_target"]) if is_soft and primary else None,
        "soft_equity_lower": band_lower if is_soft else None,
        "soft_equity_upper": band_upper if is_soft else None,
        "soft_preference": soft_dict,
        "target_source": target_source,
        "equity_target_basis": "whole_portfolio_nav_weight",
        "whole_portfolio_targets": whole_targets,
        "class_weights": current["class_weights"],
        "whole_portfolio_class_weights": current["whole_portfolio_class_weights"],
        "investable_equity_share": current["investable_equity_share"],
        "investable_capital": {
            "investable_share_of_nav": current["investable_share_of_nav"],
            "investable_value": current["investable_value"],
            "locked_or_restricted_share": current["locked_restricted_share"],
            "fixed_equity_weight": current["fixed_equity_weight"],
            "cash_weight": float(base.get("cash_weight") or 0.0),
            "deployable_equity_max": current["deployable_equity_max"],
        },
        "locked_or_restricted_weight": current["locked_or_restricted_weight"],
        "locked_restricted_share": current["locked_restricted_share"],
        "fixed_equity_weight": current["fixed_equity_weight"],
        "deployable_equity_max": current["deployable_equity_max"],
        "available_asset_classes": sorted(available_classes),
        "mandate_status": mandate_status,
        "feasibility_status": mandate_status if is_hard else ("soft_preference" if is_soft else mandate_status),
        "implementation_feasible": not blocking_gap,
        "trading_vs_economic_currency": current["trading_vs_economic_currency"],
        "currency_exposure_note": "trading currency and economic currency exposure are distinct fields; a EUR-quoted instrument can carry USD economic exposure",
        "implementation_gaps": gaps,
        "preferences": INVESTOR_PREFERENCES["preferences"],
        "hard_constraints": INVESTOR_PREFERENCES["hard"],
        "note": (
            "security_selection_within_sleeve keeps total equity exposure unchanged and optimises only "
            "securities inside it; strategic_soft_preference guides the solve toward the strategic target/band "
            "without hard bounds; implement_strategic_allocation and a hard user_specified_target enforce the "
            "target band (fractions of NAV) and report unmet targets as implementation gaps; "
            "full_multiasset_rebalance additionally rebalances asset classes (needs instruments). A mode is "
            "never silently converted into another. The equity sleeve is a fraction of NAV and is never "
            "renormalised to the whole portfolio; locked/restricted capital is distinguished from investable capital."
        ),
    }


def apply_sleeve_bounds(base: dict, weight_bounds: dict[str, dict] | None, sleeve: dict) -> dict[str, dict]:
    """Fold the equity-sleeve band into per-asset weight bounds (upper bound on aggregate equity).

    Hard mandate modes annotate ``_sleeve`` with the enforced band; the soft preference mode
    annotates ``_sleeve_soft`` with guidance only (consumed by the optimizer as a penalty
    target, never as a bound).  Other callers keep their existing per-asset bounds unchanged.
    """
    weight_bounds = dict(weight_bounds or {})
    if sleeve.get("hard_mandate"):
        weight_bounds["_sleeve"] = {
            "equity_upper": _num(sleeve.get("equity_upper")),
            "equity_lower": _num(sleeve.get("equity_lower")),
            "equity_target": _num(sleeve.get("equity_target")),
        }
        return weight_bounds
    if sleeve.get("is_soft_preference") or sleeve.get("soft_preference"):
        weight_bounds["_sleeve_soft"] = {
            "equity_target": _num(sleeve.get("soft_equity_target") or sleeve.get("equity_target")),
            "equity_lower": _num(sleeve.get("soft_equity_lower")),
            "equity_upper": _num(sleeve.get("soft_equity_upper")),
        }
        return weight_bounds
    return weight_bounds


def sleeve_budget_cap(base: dict, sleeve: dict) -> float | None:
    """Return an upper bound on total optimizable equity weight (of NAV) from a hard sleeve band.

    Soft preferences deliberately return ``None``: they must not cap the budget.
    """
    if not sleeve.get("hard_mandate"):
        return None
    return _num(sleeve.get("equity_upper"))


def sleeve_soft_target(sleeve: dict) -> dict | None:
    """Return the soft guidance dict for a soft-preference sleeve, else ``None``."""
    if sleeve.get("soft_preference"):
        return dict(sleeve["soft_preference"])
    if sleeve.get("is_soft_preference"):
        return {"target": _num(sleeve.get("soft_equity_target") or sleeve.get("equity_target")), "lower": _num(sleeve.get("soft_equity_lower")), "upper": _num(sleeve.get("soft_equity_upper"))}
    return None


def implementation_gaps(base: dict, sleeve: dict, available_instruments: set[str] | None = None) -> list[dict]:
    """Report instruments required to implement the strategic allocation that are unavailable."""
    gaps = list(sleeve.get("implementation_gaps") or [])
    seen = {(g.get("issue"), g.get("asset_class")) for g in gaps if isinstance(g, dict)}
    current = current_equity_sleeve(base)
    class_now = current["class_weights"]

    def add(gap):
        key = (gap.get("issue"), gap.get("asset_class"))
        if key not in seen:
            gaps.append(gap)
            seen.add(key)

    if sleeve.get("mode") == "full_multiasset_rebalance":
        available = _available_asset_classes(base, available_instruments)
        if available_instruments:
            # Caller-supplied instrument classes are authoritative for the multi-asset check.
            available = set(available_instruments) | {"cash"}
        whole_targets = sleeve.get("whole_portfolio_targets") or {}
        classes_to_check = set(class_now) | set(whole_targets)
        for cls in sorted(classes_to_check):
            if cls in {"equities", "cash"}:
                continue
            required = float(whole_targets.get(cls, class_now.get(cls, 0.0)) or 0.0)
            if required > 1e-6 and cls not in available:
                add({"issue": "no_instrument_for_asset_class", "asset_class": cls, "required_weight": required, "blocking": True})
        return gaps

    if sleeve.get("hard_mandate") or sleeve.get("is_soft_preference"):
        # Whole-portfolio targets needing instruments that do not exist (also covered inside
        # equity_sleeve_constraints; de-duplicated here for sleeves built by other callers).
        available = _available_asset_classes(base, available_instruments)
        for cls, target_w in (sleeve.get("whole_portfolio_targets") or {}).items():
            if float(target_w) > float(class_now.get(cls, 0.0)) + 1e-9 and cls not in available:
                add(
                    {
                        "issue": "unmet_asset_class_target_no_permitted_instrument",
                        "asset_class": cls,
                        "target": float(target_w),
                        "current": float(class_now.get(cls, 0.0)),
                        "blocking": bool(sleeve.get("hard_mandate")),
                    }
                )
    return gaps


__all__ = [
    "HARD_MANDATE_MODES",
    "INVESTOR_PREFERENCES",
    "MODES",
    "MODE_SEMANTICS",
    "SOFT_PREFERENCE_MODES",
    "apply_sleeve_bounds",
    "current_equity_sleeve",
    "equity_sleeve_constraints",
    "implementation_gaps",
    "resolve_mode",
    "sleeve_budget_cap",
    "sleeve_soft_target",
]
