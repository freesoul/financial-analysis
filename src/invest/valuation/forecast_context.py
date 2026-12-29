"""Contextual economic forecast guides, separate from mathematical feasibility.

With no relevant context, legacy bounds remain in force for compatibility.
Context uses fractional rates: history and industry are metric-to-sequence (or
percentile-dictionary) mappings; inflation and market_growth are nominal rates.
Guides are judgmental, not statistical confidence intervals.
"""

from __future__ import annotations

from .common import require_finite


def _observations(data, metric):
    values = data.get(metric, [])
    if isinstance(values, dict):
        values = list(values.values())
    if isinstance(values, (int, float)):
        values = [values]
    result = [float(value) for value in values]
    require_finite(*result, message=f"non-finite context for {metric}", error_type=ValueError)
    return result


def validate_forecast(assumptions: dict, *, context: dict, feasibility: dict | None = None) -> dict:
    """Validate metric-to-value or metric-to-assumption mappings without clipping.

    Assumption objects accept value/values, mechanism or citation, evidence_ids,
    and source. History and industry evidence are checked independently. The
    optional feasibility mapping accepts wacc, terminal_growth and terminal_fcff.
    Feasibility violations raise ValueError; economic violations are returned.
    """
    feasibility = feasibility or {}
    for key in ("wacc", "terminal_growth", "terminal_fcff"):
        if key in feasibility:
            require_finite(float(feasibility[key]), message=f"{key} must be finite", error_type=ValueError)
    if "wacc" in feasibility and "terminal_growth" in feasibility and feasibility["wacc"] <= feasibility["terminal_growth"]:
        raise ValueError("wacc must exceed terminal growth")
    if "terminal_fcff" in feasibility and feasibility["terminal_fcff"] < 0:
        raise ValueError("terminal FCFF cannot be negative")

    accepted, flags, rejected = [], [], []
    history = context.get("history") or {}
    industry = context.get("industry") or {}
    legacy = {"revenue_growth": (None, 1.0), "terminal_growth": (-0.05, 0.08), "ebit_margin": (-3.0, 1.0), "gross_margin": (0.0, 1.0), "terminal_margin": (0.0, 1.0)}
    for metric, raw in assumptions.items():
        item = raw if isinstance(raw, dict) else {"value": raw}
        values = item.get("values", item.get("value"))
        values = values if isinstance(values, (list, tuple)) else [values]
        mechanism = item.get("mechanism") or item.get("economic_mechanism") or item.get("citation")
        evidence = item.get("evidence") or item.get("evidence_ids") or item.get("citation")
        historical = _observations(history, metric)
        peers = _observations(industry, metric)
        bounds = []
        for label, observations in (("history", historical), ("industry", peers)):
            if observations:
                allowance = max(0.05, (max(observations) - min(observations)) * 0.5)
                bounds.append((label, min(observations) - allowance, max(observations) + allowance))
        if metric == "revenue_growth" and context.get("market_growth") is not None:
            market = float(context["market_growth"])
            require_finite(market, message="market_growth must be finite", error_type=ValueError)
            ceiling = max([market, *historical, *peers]) * 1.5 + 0.05
            bounds.append(("market_growth", None, ceiling))
        if metric == "terminal_growth":
            proxies = [float(context[key]) for key in ("inflation", "market_growth") if context.get(key) is not None]
            require_finite(*proxies, message="terminal growth proxies must be finite", error_type=ValueError)
            if proxies:
                bounds.append(("currency_growth_proxy", min(proxies) - 0.05, max(proxies) + 0.025))
        if not bounds and metric in legacy:
            bounds.append(("legacy", *legacy[metric]))
        elif bounds and metric in legacy:
            bounds.append(("legacy_reference", *legacy[metric]))
        errors = []
        for value in values:
            value = float(value)
            require_finite(value, message=f"{metric} must be finite", error_type=ValueError)
            if metric == "revenue_growth" and value <= -1:
                raise ValueError("revenue_growth must exceed -100%")
            if metric in {"cash_tax_rate", "terminal_roi"} and not 0 <= value <= 1:
                raise ValueError(f"{metric} must be between 0 and 1")
            for label, low, high in bounds:
                if (low is not None and value < low) or (high is not None and value > high):
                    flag = {"metric": metric, "value": value, "bound": [low, high], "reason": f"departure_from_{label}", "severity": "warning" if mechanism and label != "legacy" else "error"}
                    flags.append(flag)
                    if not mechanism or label == "legacy":
                        errors.append(flag)
        if str(item.get("source", "")).lower() in {"ai", "hypothesis"} and not (mechanism or evidence):
            errors.append({"metric": metric, "reason": "ai_hypothesis_requires_mechanism_or_evidence"})
        if errors:
            rejected.append({"metric": metric, "reason": errors[0]["reason"]})
        else:
            accepted.append({"metric": metric, **item})
    return {"accepted": accepted, "flags": flags, "rejected": rejected, "context_used": dict(context)}
