"""Pure, versioned research-importance policy.

Depth is selected from explicit portfolio exposure and risk signals, not from cache
presence. News verification changes the tier independently: verified material reporting
raises the normal target by one tier, unresolved credible reporting sets a standard floor,
and only a recorded thesis-changing event authorises deep research. Volume is a screening
signal and never deep research by itself.
"""

from __future__ import annotations

import math

from ..coercion import as_text, to_float
from .research_outcomes import DEPTHS

POLICY_VERSION = "research_importance_policy_v2"
DEPTH_ORDER = DEPTHS
EXPOSURE_THRESHOLDS = {"standard": 0.01, "deep": 0.10}
POLICY_THRESHOLDS = {"standard": 0.25, "deep": 0.58}
SEVERITY_VALUES = {"none": 0.0, "low": 0.15, "medium": 0.4, "high": 0.75, "critical": 1.0}


def _number(value, default=0.0) -> float:
    parsed = to_float(value, default)
    return float(default if parsed is None else parsed)


def _bump(depth: str, tiers: int = 1) -> str:
    index = min(len(DEPTH_ORDER) - 1, DEPTH_ORDER.index(depth) + tiers)
    return DEPTH_ORDER[index]


def _exposure_base(weight: float | None) -> tuple[str, str]:
    if weight is None:
        return "standard", "unknown_eligible_exposure_starts_standard"
    if weight >= EXPOSURE_THRESHOLDS["deep"]:
        return "deep", "eligible_exposure_at_least_10pct_starts_deep"
    if weight >= EXPOSURE_THRESHOLDS["standard"]:
        return "standard", "eligible_exposure_at_least_1pct_starts_standard"
    return "quick", "eligible_exposure_below_1pct_starts_quick"


def select_target_depth(
    *,
    nav_weight: float | None,
    risk_scaled: float = 0.0,
    highest_severity: str | None = None,
    decision_impact: float = 0.0,
    missing_critical: bool = False,
    news: dict | None = None,
    volume: dict | None = None,
) -> dict:
    """Return target depth, policy version and explicit signal breakdown.

    Documented fallback rules are authoritative: known eligible exposure sets the base tier
    (>=10% deep, >=1% standard, <1% quick), unknown exposure starts at standard pending
    verification, and high/critical red flags, high risk contribution, decision-critical gaps,
    verified material news and extreme volume can raise the target. Unresolved credible
    reporting sets a standard floor and volume alone never authorises deep research.
    """
    news = news if isinstance(news, dict) else {}
    volume = volume if isinstance(volume, dict) else {}
    weight = None if nav_weight is None else max(0.0, min(1.0, _number(nav_weight)))
    effective_weight = float(weight or 0.0)
    risk = max(0.0, min(1.0, _number(risk_scaled)))
    decision = max(0.0, min(1.0, _number(decision_impact)))
    severity = as_text(highest_severity).casefold() or "none"
    severity_signal = SEVERITY_VALUES.get(severity, 0.0)
    exposure_signal = min(1.0, math.sqrt(min(1.0, effective_weight / 0.10))) if effective_weight > 0 else 0.0
    score = 0.45 * exposure_signal + 0.30 * risk + 0.15 * severity_signal + 0.10 * decision
    base, base_reason = _exposure_base(weight)
    target = base
    adjustments: list[str] = [] if weight is not None else ["unknown eligible NAV weight starts at standard pending verification"]
    overrides: list[str] = []
    if severity in {"critical", "high"}:
        overrides.append(f"{severity} red-flag severity retains deep research override")
    if risk >= 0.5:
        overrides.append("high risk contribution retains deep research override")
    if decision >= 0.7 and missing_critical:
        overrides.append("decision-critical missing stage retains deep research override")
    if overrides:
        target = "deep"
        adjustments.extend(overrides)
    if volume.get("volume_spike"):
        if target == "quick":
            target = "standard"
            adjustments.append("extreme relative volume without news is a standard-depth screening signal")
        if target != "deep":
            adjustments.append("volume alone cannot authorise deep research")
    if news.get("thesis_changing"):
        target = "deep"
        adjustments.append("recorded thesis-changing credible event authorises deep research")
    elif news.get("verified_material"):
        adjusted = _bump(target)
        if adjusted != target:
            adjustments.append(f"verified material news raises target from {target} to {adjusted}")
            target = adjusted
    elif news.get("unresolved_material"):
        if target == "quick":
            target = "standard"
            adjustments.append("credible unresolved material reporting requires at least standard research")
    rank_bonus = 0.0
    if news.get("recently_material_7d"):
        rank_bonus += 1.0
    if volume.get("volume_spike"):
        rank_bonus += 0.35
    if news.get("verified_material"):
        rank_bonus += 0.5
    elif news.get("unresolved_material"):
        rank_bonus += 0.25
    return {
        "policy_version": POLICY_VERSION,
        "target_depth": target,
        "normal_depth": base,
        "importance_band": base,
        "importance_score": round(score, 6),
        "components": {
            "exposure_signal": round(exposure_signal, 6),
            "nav_weight": round(effective_weight, 6),
            "nav_weight_known": weight is not None,
            "exposure_band": base,
            "risk_scaled": round(risk, 6),
            "severity_signal": round(severity_signal, 6),
            "decision_impact": round(decision, 6),
            "missing_critical": bool(missing_critical),
        },
        "news_adjustment": {
            "recently_material_7d": bool(news.get("recently_material_7d")),
            "verified_material": bool(news.get("verified_material")),
            "unresolved_material": bool(news.get("unresolved_material")),
            "thesis_changing": bool(news.get("thesis_changing")),
            "event_ids": sorted({str(row.get("event_key")) for row in news.get("material_events") or [] if isinstance(row, dict) and row.get("event_key")}),
        },
        "volume_adjustment": {
            "volume_spike": bool(volume.get("volume_spike")),
            "relative_volume": volume.get("relative_volume"),
            "available": bool(volume.get("available")),
            "missing_reason": volume.get("missing_reason"),
            "listing_id": volume.get("listing_id"),
        },
        "rank_bonus": round(rank_bonus, 6),
        "adjustments": adjustments,
        "promotions": list(overrides),
        "reasons": [
            base_reason,
            f"exposure signal {exposure_signal:.2f} for {effective_weight:.2%} eligible NAV weight"
            + (" (unknown; treated as standard)" if weight is None else ""),
            f"risk signal {risk:.2f}",
            *([f"red-flag severity {severity}"] if severity not in {"none", "low"} else []),
            *adjustments,
        ],
    }


__all__ = [
    "DEPTH_ORDER",
    "EXPOSURE_THRESHOLDS",
    "POLICY_THRESHOLDS",
    "POLICY_VERSION",
    "SEVERITY_VALUES",
    "select_target_depth",
]
