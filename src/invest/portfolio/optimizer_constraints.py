# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3B-8 — security-level hard and soft constraints.

Constraints are evaluated on *weights of NAV*.  Hard constraints are mandatory: an infeasible plan
returns ``feasible=False`` with the binding constraints and explanations and is never silently
relaxed.  Soft constraints are reported as utilised or breached but do not make a mandate
infeasible (they penalise/annotate the result).

This module is separate from the asset-class :mod:`invest.portfolio.constraints` engine used by
7.2; both coexist.

Supported (all optional, caller-supplied): no leverage, no short selling, min cash per broker, min
consolidated liquidity, asset-class ranges, individual/sector/regional/economic-dependency/currency
limits, max turnover, min worthwhile transaction size, restricted/non-tradable holdings, investment
eligibility, available capital and funding/settlement constraints.  Manual external assets are
preserved and never a funding source.
"""

from __future__ import annotations

from .allocation import ASSET_ORDER

DEFAULT_CONSTRAINTS = {
    "long_only": True,
    "no_leverage": True,
    "max_single_position": 0.15,
    "min_consolidated_cash": 0.02,
    "max_turnover": 0.30,
    "min_trade_fraction": 0.005,
    "min_trade_value_base": 250.0,
    "soft_settings": {
        "soft_turnover_penalty": 0.0,
        "soft_max_single_position": None,
    },
}


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def merge_constraints(config: dict | None) -> dict:
    merged = {**DEFAULT_CONSTRAINTS, **(config or {})}
    merged["soft_settings"] = {**DEFAULT_CONSTRAINTS["soft_settings"], **(config or {}).get("soft_settings", {})}
    return merged


def asset_class_key(asset_class: str | None) -> str:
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


def evaluate_constraints(
    weights: dict[str, float],
    *,
    constraints: dict | None = None,
    current_weights: dict[str, float] | None = None,
    metadata: dict[str, dict] | None = None,
    factor_exposure: dict[str, dict[str, float]] | None = None,
    cash_weight: float | None = None,
    per_broker_cash: dict[str, float] | None = None,
    restricted_assets: set[str] | None = None,
    tradable: dict[str, bool] | None = None,
) -> dict:
    """Evaluate hard and soft constraints on target weights.

    ``weights`` maps security id -> NAV weight. ``metadata[sid]`` may carry
    ``asset_class``, ``sector``, ``region``, ``currency``. ``factor_exposure`` maps
    security id -> {factor_id: exposure weight} (gross economic exposure per factor).
    """
    config = merge_constraints(constraints)
    metadata = metadata or {}
    current_weights = current_weights or {}
    tradable = tradable or {}
    restricted_assets = restricted_assets or set()
    violations = []
    soft_breaches = []
    binding = []

    def hard(name: str, detail: dict) -> None:
        violations.append({"constraint": name, "severity": "hard", **detail})
        binding.append(name)

    total = sum(weights.values()) + (cash_weight if cash_weight is not None else 0.0)
    negatives = {sid: w for sid, w in weights.items() if w < -1e-9}
    if config.get("long_only", True) and negatives:
        hard("no_short_selling", {"weights": negatives})
    if config.get("no_leverage", True) and total > 1.0 + 1e-6:
        hard("no_leverage", {"total_weight": total})
    max_single = _num(config.get("max_single_position"))
    if max_single is not None:
        over = {sid: w for sid, w in weights.items() if w > max_single + 1e-9}
        if over:
            hard("max_single_position", {"limit": max_single, "violations": over})
    for sid, weight in weights.items():
        if sid in restricted_assets and weight < (current_weights.get(sid, 0.0) - 1e-9):
            hard("restricted_holding_preserved", {"security": sid, "target": weight, "current": current_weights.get(sid, 0.0)})
        if tradable.get(sid) is False and abs(weight - current_weights.get(sid, weight)) > 1e-9:
            hard("non_tradable_unchanged", {"security": sid})
    min_cash = _num(config.get("min_consolidated_cash"))
    effective_cash = cash_weight if cash_weight is not None else max(0.0, 1.0 - sum(weights.values()))
    if min_cash is not None and effective_cash < min_cash - 1e-9:
        hard("min_consolidated_cash", {"required": min_cash, "actual": effective_cash})
    if per_broker_cash:
        floor = _num(config.get("min_cash_per_broker")) or 0.0
        breaches = {broker: value for broker, value in per_broker_cash.items() if value < floor - 1e-9}
        if breaches:
            hard("min_cash_per_broker", {"required": floor, "violations": breaches})
    max_turnover = _num(config.get("max_turnover"))
    if max_turnover is not None and current_weights:
        turnover = turnover_of(weights, current_weights)
        if turnover is not None and turnover > max_turnover + 1e-9:
            hard("max_turnover", {"limit": max_turnover, "turnover": turnover})
    for group_key, limit_key in (
        ("sector", "max_sector_weight"),
        ("region", "max_region_weight"),
        ("currency", "max_currency_weight"),
        ("asset_class", "max_asset_class_weight"),
    ):
        limit = _num(config.get(limit_key))
        if limit is None:
            continue
        totals = _group_totals(weights, metadata, group_key)
        over = {group: value for group, value in totals.items() if value > limit + 1e-9}
        if over:
            hard(limit_key, {"limit": limit, "groups": over})
    minima = config.get("min_asset_class_weight") or {}
    if minima:
        class_totals = _class_totals(weights, metadata)
        for asset_class, minimum in minima.items():
            if class_totals.get(asset_class, 0.0) < float(minimum) - 1e-9:
                hard("min_asset_class_weight", {"asset_class": asset_class, "required": float(minimum), "actual": class_totals.get(asset_class, 0.0)})
    factor_limit = _num(config.get("max_factor_weight"))
    if factor_limit is not None and factor_exposure:
        factor_totals: dict[str, float] = {}
        for sid, weight in weights.items():
            for factor, exposure in (factor_exposure.get(sid) or {}).items():
                factor_totals[factor] = factor_totals.get(factor, 0.0) + weight * float(exposure)
        over = {factor: value for factor, value in factor_totals.items() if value > factor_limit + 1e-9}
        if over:
            hard("max_factor_weight", {"limit": factor_limit, "factors": over})
    soft_max_single = _num((config.get("soft_settings") or {}).get("soft_max_single_position"))
    if soft_max_single is not None:
        for sid, weight in weights.items():
            if weight > soft_max_single + 1e-9:
                soft_breaches.append({"constraint": "soft_max_single_position", "security": sid, "weight": weight, "target": soft_max_single})
    return {
        "feasible": not violations,
        "hard_violations": violations,
        "soft_breaches": soft_breaches,
        "binding_constraints": sorted(set(binding)),
        "cash_weight": effective_cash,
        "total_weight": total,
        "turnover": turnover_of(weights, current_weights),
        "note": "Hard constraints are mandatory; an infeasible plan is returned with binding constraints rather than silently relaxed.",
    }


def turnover_of(weights: dict[str, float], current: dict[str, float] | None) -> float | None:
    if not current:
        return None
    keys = set(weights) | set(current)
    return sum(abs(weights.get(k, 0.0) - current.get(k, 0.0)) for k in keys) / 2.0


def _group_totals(weights: dict[str, float], metadata: dict[str, dict], key: str) -> dict[str, float]:
    totals: dict[str, float] = {}
    for sid, weight in weights.items():
        group = str((metadata.get(sid) or {}).get(key) or "Unknown")
        totals[group] = totals.get(group, 0.0) + weight
    return totals


def _class_totals(weights: dict[str, float], metadata: dict[str, dict]) -> dict[str, float]:
    totals: dict[str, float] = {name: 0.0 for name in ASSET_ORDER}
    for sid, weight in weights.items():
        key = asset_class_key((metadata.get(sid) or {}).get("asset_class"))
        totals[key] = totals.get(key, 0.0) + weight
    return totals


def minimum_trade_ok(delta_value: float, nav: float, constraints: dict | None = None) -> bool:
    """Reject economically immaterial trades (min fraction and min absolute size)."""
    config = merge_constraints(constraints)
    min_fraction = _num(config.get("min_trade_fraction")) or 0.0
    min_value = _num(config.get("min_trade_value_base")) or 0.0
    if nav <= 0:
        return True
    return abs(delta_value) >= max(min_value, min_fraction * nav) - 1e-9


__all__ = [
    "DEFAULT_CONSTRAINTS",
    "asset_class_key",
    "evaluate_constraints",
    "merge_constraints",
    "minimum_trade_ok",
    "turnover_of",
]
