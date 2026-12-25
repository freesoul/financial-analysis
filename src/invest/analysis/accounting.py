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

from .classification import CANONICAL_BUSINESS_ARCHETYPES, canonical_business_archetype

# Canonical archetype -> accounting bridge. Only two bridges are defined; every other
# canonical archetype uses the general bridge. Keeping this map keyed on the canonical
# taxonomy (not free text) makes the bridge stable across research depths (7.2G.1).
CANONICAL_ARCHETYPE_BRIDGE = {
    "media_streaming": "streaming",
    "software_saas": "software",
}


def _bridge_canonical_archetype(profile: dict, classification: dict, canonical_archetype: str | None) -> tuple[str, dict]:
    """Resolve the canonical archetype, falling back to the shared deterministic resolver.

    Precedence: explicit argument > classification canonical > the company classification already
    stored on the profile (``profile["classification"]``) > deterministic recomputation. The bridge
    therefore consumes the canonical archetype computed once by the analysis pipeline instead of
    re-deriving an identity from a volatile free-text label.
    """
    explicit = str(canonical_archetype or "").strip().lower()
    if explicit in CANONICAL_BUSINESS_ARCHETYPES:
        return explicit, classification.get("canonical_evidence") or {}
    stored = str(classification.get("canonical_archetype") or "").strip().lower()
    if stored in CANONICAL_BUSINESS_ARCHETYPES:
        return stored, classification.get("canonical_evidence") or {}
    profile_classification = (profile or {}).get("classification")
    if isinstance(profile_classification, dict):
        profile_canonical = str(profile_classification.get("canonical_archetype") or "").strip().lower()
        if profile_canonical in CANONICAL_BUSINESS_ARCHETYPES and (profile_canonical != "other" or not classification):
            return profile_canonical, profile_classification.get("canonical_evidence") or {}
    label = str(classification.get("classification") or "")
    tags = classification.get("tags") or []
    text = " ".join(part for part in (label, " ".join(str(tag) for tag in tags), str((profile or {}).get("industry") or "")) if part)
    derived = canonical_business_archetype(
        tags=tags,
        revenue_model_text=text,
        industry=str((profile or {}).get("industry") or ""),
        provider_description=str((profile or {}).get("description") or ""),
        business_text=text,
    )
    return derived["archetype"], derived


def assess_accounting_bridge(profile: dict, classification: dict | None = None, canonical_archetype: str | None = None) -> dict:
    """Return the industry accounting bridge and its forecast propagation / limitation.

    The bridge archetype is derived from the canonical business archetype (passed explicitly,
    stored on the classification, or computed deterministically from the same signals), never
    from a raw free-text label. Result keys:
      - ``archetype``: ``streaming`` | ``software`` | ``general``
      - ``canonical_archetype``: the canonical taxonomy entry that produced the bridge
      - ``content_investment_m``: incremental content cash investment added to the FCFF capex base (or None)
      - ``applies_to_forecast``: whether a numeric adjustment is applied
      - ``limitation``: human-readable limitation when the adjustment could not be reconstructed
      - ``reliability_cap``: confidence cap to apply when data are missing for a capital-light archetype
      - ``detail``: supporting values for disclosure
    """
    actuals = (profile or {}).get("actuals") or {}
    classification = classification or {}
    canonical, canonical_evidence = _bridge_canonical_archetype(profile, classification, canonical_archetype)
    bridge_archetype = CANONICAL_ARCHETYPE_BRIDGE.get(canonical, "general")

    revenue = _num(actuals.get("revenue"))
    da = _num(actuals.get("depreciation_amortization")) or 0.0
    content_prod = _num(actuals.get("content_production"))
    content_amort = _num(actuals.get("content_amortization"))
    capex_tangible = _num(actuals.get("capex_tangible")) if actuals.get("capex_tangible") is not None else _num(actuals.get("capex"))
    capex_intangible = _num(actuals.get("capex_intangible")) or 0.0

    if bridge_archetype == "streaming":
        cash_additions = _num(actuals.get("content_cash_additions"))
        cash_payments = _num(actuals.get("content_cash_payments"))
        liability_change = _num(actuals.get("content_liability_change"))
        # These filing-specific fields are not among build_profile's translated monetary keys.
        if profile.get("reporting_currency") and profile.get("valuation_currency") and profile["reporting_currency"] != profile["valuation_currency"]:
            rate = _num(profile.get("reporting_to_valuation_rate"))
            if rate and rate > 0:
                content_prod, content_amort, cash_additions, cash_payments, liability_change = (
                    value / rate if value is not None else None for value in (content_prod, content_amort, cash_additions, cash_payments, liability_change)
                )
            else:
                return {
                    "archetype": "streaming",
                    "canonical_archetype": canonical,
                    "content_investment_m": None,
                    "applies_to_forecast": False,
                    "reconciled": False,
                    "limitation": "Content investment unavailable: reporting-to-valuation FX rate missing",
                    "missing_observations": ["reporting-to-valuation FX rate missing"],
                    "reliability_cap": "partial",
                    "detail": {"canonical_evidence": canonical_evidence},
                }
        issues = [issue for issue in actuals.get("_accounting_observation_issues") or [] if issue.startswith("content_")]
        missing = []
        if actuals.get("_accounting_da_period", "annual") != "annual":
            missing.append("period mismatch between annual content amortization and forecast D&A")
        if content_prod is None and cash_additions is None:
            missing.append("content additions table not found")
        if content_amort is None:
            missing.append("content amortization table not found")
        reconciled = False
        discrepancy = None
        if cash_payments is not None or liability_change is not None:
            if content_prod is None:
                missing.append("total content additions required for reconciliation")
            if cash_payments is None:
                missing.append("cash payments for content not found")
            if liability_change is None:
                missing.append("change in content liabilities not found")
            if not missing:
                expected = content_prod - content_amort - liability_change
                discrepancy = expected - cash_payments
                tolerance = max(0.001, 0.05 * max(abs(expected), abs(cash_payments)))
                reconciled = abs(discrepancy) <= tolerance
                if not reconciled:
                    missing.append(
                        f"content reconciliation discrepancy: additions - amortization - liability change = {expected:.3f}m, cash payments = {cash_payments:.3f}m (tolerance {tolerance:.3f}m)"
                    )
        if not missing:
            incremental = max(0.0, cash_additions if cash_additions is not None else content_prod - content_amort)
            return {
                "archetype": "streaming",
                "canonical_archetype": canonical,
                "content_investment_m": incremental,
                "applies_to_forecast": incremental > 0,
                "limitation": None,
                "reliability_cap": None,
                "reconciled": reconciled,
                "detail": {
                    "content_production_m": content_prod,
                    "content_amortization_m": content_amort,
                    "tangible_capex_m": capex_tangible,
                    "depreciation_amortization_m": da,
                    "canonical_evidence": canonical_evidence,
                    "definition": "cash additions" if cash_additions is not None else "unreconciled proxy: total additions less amortization",
                    "content_cash_additions_m": cash_additions,
                    "content_cash_payments_m": cash_payments,
                    "content_liability_change_m": liability_change,
                    "reconciliation_discrepancy_m": discrepancy,
                    "note": "Content amortization remains in D&A; only the incremental investment is added to the FCFF capex base.",
                },
            }
        missing = list(dict.fromkeys(missing + issues))
        return {
            "archetype": "streaming",
            "canonical_archetype": canonical,
            "content_investment_m": None,
            "applies_to_forecast": False,
            "limitation": "Content investment unavailable: " + "; ".join(missing),
            "reliability_cap": "partial",
            "reconciled": False,
            "missing_observations": missing,
            "detail": {"content_production_m": content_prod, "content_amortization_m": content_amort, "canonical_evidence": canonical_evidence},
        }

    if bridge_archetype == "software":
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
            "canonical_archetype": canonical,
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
                "canonical_evidence": canonical_evidence,
                "note": "Capitalized software and acquired intangibles already flow into capex; the gap versus D&A indicates whether negative reinvestment is economically plausible.",
            },
        }

    return {
        "archetype": "general",
        "canonical_archetype": canonical,
        "content_investment_m": None,
        "applies_to_forecast": False,
        "limitation": None,
        "reliability_cap": None,
        "detail": {"canonical_evidence": canonical_evidence},
    }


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
        result["missing_observations"] = bridge.get("missing_observations", [])
        result["note"] = bridge.get("limitation") or "bridge does not adjust forecast cash flows"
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


__all__ = ["CANONICAL_ARCHETYPE_BRIDGE", "apply_accounting_bridge_to_actuals", "assess_accounting_bridge", "verify_accounting_bridge_effect"]
