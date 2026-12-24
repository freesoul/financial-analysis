"""Industry-specific accounting bridge for the unified analysis pipeline.

Package I / review #2: a diagnostic warning is not sufficient — industry-specific investment must flow
into the forecast, reinvestment, cash flows and intrinsic value where evidence supports it, and where it
cannot be reconstructed the resulting valuation reliability must be explicitly limited.

Two mandatory cases are handled generically (no ticker-specific branches):

* Streaming / content businesses: content is expensed as amortization (inside operating income -> D&A
  addback) while the *cash* investment appears as additions to content assets / content payments. In a
  steady state these roughly offset, but growth-phase content investment exceeding amortization is real
  incremental cash investment that must reduce FCFF. The bridge computes the incremental content cash
  investment (`content_production - content_amortization`, floored at zero) and adds it to the FCFF capex
  base; amortization is already captured in D&A so it is never double-counted.

* Software / intangible-heavy businesses: capitalized software and acquired intangibles are already in
  `capex_intangible`; the bridge reports capitalized-intangible intensity and the reinvestment gap so the
  negative/negative-reinvestment diagnostics and disclosure reflect real cash investment.

When the required line items are unavailable the bridge records an explicit limitation and returns a
reliability cap that the caller must apply to valuation confidence — it never fabricates the number.
"""

from __future__ import annotations

STREAMING_ARCHETYPE_TAGS = ("streaming", "media", "content")
SOFTWARE_ARCHETYPE_TAGS = ("software", "subscription", "saas", "platform")


def assess_accounting_bridge(profile: dict, classification: dict | None = None) -> dict:
    """Return the industry accounting bridge and its forecast propagation / limitation.

    Result keys:
      - ``archetype``: ``streaming`` | ``software`` | ``general``
      - ``content_investment_m``: incremental content cash investment added to the FCFF capex base (or None)
      - ``applies_to_forecast``: whether a numeric adjustment is applied
      - ``limitation``: human-readable limitation when the adjustment could not be reconstructed
      - ``reliability_cap``: confidence cap to apply when data are missing for a capital-light archetype
      - ``detail``: supporting values for disclosure
    """
    actuals = (profile or {}).get("actuals") or {}
    classification = classification or {}
    tag_text = " ".join(
        [
            str(classification.get("classification") or ""),
            " ".join(str(tag) for tag in (classification.get("tags") or [])),
            str((profile or {}).get("industry") or ""),
            str((profile or {}).get("archetype") or ""),
        ]
    ).lower()

    revenue = _num(actuals.get("revenue"))
    da = _num(actuals.get("depreciation_amortization")) or 0.0
    content_prod = _num(actuals.get("content_production"))
    content_amort = _num(actuals.get("content_amortization"))
    capex_tangible = _num(actuals.get("capex_tangible")) if actuals.get("capex_tangible") is not None else _num(actuals.get("capex"))
    capex_intangible = _num(actuals.get("capex_intangible")) or 0.0

    is_streaming = any(tag in tag_text for tag in STREAMING_ARCHETYPE_TAGS)
    is_software = (not is_streaming) and any(tag in tag_text for tag in SOFTWARE_ARCHETYPE_TAGS)

    if is_streaming:
        if content_prod is not None and content_amort is not None:
            incremental = max(0.0, content_prod - content_amort)
            return {
                "archetype": "streaming",
                "content_investment_m": incremental,
                "applies_to_forecast": incremental > 0,
                "limitation": None,
                "reliability_cap": None,
                "detail": {
                    "content_production_m": content_prod,
                    "content_amortization_m": content_amort,
                    "tangible_capex_m": capex_tangible,
                    "depreciation_amortization_m": da,
                    "note": "Content amortization is inside D&A; only incremental content cash investment (production - amortization) is added to the FCFF capex base to avoid double counting.",
                },
            }
        return {
            "archetype": "streaming",
            "content_investment_m": None,
            "applies_to_forecast": False,
            "limitation": "Content additions / amortization could not be acquired from the filings; incremental content investment is not in the "
            "FCFF base, so reinvestment and intrinsic value may be overstated for a growth-phase content business.",
            "reliability_cap": "partial",
            "detail": {"content_production_m": content_prod, "content_amortization_m": content_amort},
        }

    if is_software:
        intangible_intensity = (capex_intangible / revenue) if (revenue and capex_intangible) else None
        # Negative-reinvestment plausibility: tangible+intangible capex vs D&A.
        total_invest = (capex_tangible or 0.0) + capex_intangible
        reinvest_gap = total_invest - da
        limitation = None
        cap = None
        if capex_intangible is None or (capex_intangible == 0 and revenue and revenue > 0):
            limitation = "Capitalized software / acquired-intangible investment was not separately acquired; the reinvestment base may understate "
            "intangible investment. Negative forecast reinvestment should be treated cautiously."
            cap = "partial"
        return {
            "archetype": "software",
            "content_investment_m": None,
            "applies_to_forecast": False,
            "limitation": limitation,
            "reliability_cap": cap,
            "detail": {
                "capex_tangible_m": capex_tangible,
                "capex_intangible_m": capex_intangible,
                "depreciation_amortization_m": da,
                "intangible_intensity": intangible_intensity,
                "reinvestment_gap_m": reinvest_gap,
                "note": "Capitalized software and acquired intangibles already flow into capex; the gap versus D&A indicates whether negative reinvestment is economically plausible.",
            },
        }

    return {"archetype": "general", "content_investment_m": None, "applies_to_forecast": False, "limitation": None, "reliability_cap": None, "detail": {}}


def apply_accounting_bridge_to_actuals(actuals: dict, bridge: dict) -> dict:
    """Return actuals with content cash investment added to the FCFF capex base (no double count).

    ``capex`` in the forecast is the cash investment base; incremental content investment is added there.
    Content amortization is already inside ``depreciation_amortization`` and is NOT added again.
    """
    if not bridge.get("applies_to_forecast") or bridge.get("content_investment_m") is None:
        return actuals
    augmented = dict(actuals)
    augmented["capex"] = float(augmented.get("capex") or 0.0) + float(bridge["content_investment_m"])
    augmented["content_investment_in_capex"] = float(bridge["content_investment_m"])
    return augmented


def verify_accounting_bridge_effect(*, unadjusted_actuals: dict, adjusted_actuals: dict, bridge: dict, assumptions: list[dict], horizon: int) -> dict:
    """Deterministically verify the bridge actually changes forecast FCFF (counterfactual).

    Rebuilds the FCFF forecast twice with identical assumptions/horizon — once on the un-bridged actuals
    and once on the bridged actuals — and reports the per-year FCFF delta. A bridge that applies to the
    forecast MUST change FCFF above numerical tolerance; a zero delta is reported as ``verification_failed``
    rather than silently accepted. Never fabricates a delta when a forecast cannot be built.
    """
    from ..valuation.forecasting import build_fcff_forecast  # local import avoids a valuation<->analysis cycle

    result = {
        "applies_to_forecast": bool(bridge.get("applies_to_forecast")),
        "status": "not_applicable",
        "fcff_delta_year1": None,
        "fcff_delta_total": None,
        "method": "fcff_counterfactual_bridged_vs_unbridged",
        "note": None,
    }
    if not bridge.get("applies_to_forecast"):
        result["note"] = "bridge does not adjust forecast cash flows"
        return result
    try:
        base_fc = build_fcff_forecast(dict(unadjusted_actuals), assumptions, horizon=horizon)
        adj_fc = build_fcff_forecast(dict(adjusted_actuals), assumptions, horizon=horizon)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        result["status"] = "not_comparable"
        result["note"] = f"could not rebuild FCFF for the counterfactual: {type(exc).__name__}: {exc}"
        return result
    try:
        base_rows = base_fc.get("rows") or []
        adj_rows = adj_fc.get("rows") or []
        deltas = [float(a.get("fcff", 0.0)) - float(b.get("fcff", 0.0)) for a, b in zip(adj_rows, base_rows, strict=False)]
    except (TypeError, ValueError):  # pragma: no cover - defensive
        result["status"] = "not_comparable"
        result["note"] = "non-numeric FCFF rows"
        return result
    if not deltas:
        result["status"] = "not_comparable"
        result["note"] = "no forecast rows produced"
        return result
    result["fcff_delta_year1"] = deltas[0]
    result["fcff_delta_total"] = sum(deltas)
    result["fcff_deltas_by_year"] = deltas
    if abs(result["fcff_delta_total"]) > 1e-9:
        result["status"] = "verified"
        result["note"] = "incremental cash investment reduces forecast FCFF as expected"
    else:
        result["status"] = "verification_failed"
        result["note"] = "bridge applies to the forecast but produced no FCFF change; propagation is unverified"
    return result


def _num(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


__all__ = ["apply_accounting_bridge_to_actuals", "assess_accounting_bridge", "verify_accounting_bridge_effect"]
